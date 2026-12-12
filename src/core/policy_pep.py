from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from src.core.auth import CurrentUser
from src.core.policy_engine import (
    AutonomyLevel,
    PolicyDecision,
    PolicyEngine,
    PolicyRequest,
)
from src.core.security import ispeziona_output_dlp


class PolicyDeniedError(PermissionError):
    """Eccezione sollevata quando il PolicyEngine nega deterministicamente un'operazione."""

    def __init__(self, decision: PolicyDecision, request: PolicyRequest) -> None:
        self.decision = decision
        self.request = request
        super().__init__(f"[{decision.matched_rule}] {decision.reason}")


class ApprovalRequiredError(PermissionError):
    """Eccezione sollevata quando l'operazione richiede conferma umana (SINGLE/DUAL APPROVAL)."""

    def __init__(self, decision: PolicyDecision, request: PolicyRequest) -> None:
        self.decision = decision
        self.request = request
        super().__init__(f"[{decision.autonomy_level.value}] {decision.reason}")


def _emit_audit(
    log_fn: Optional[Callable[..., None]],
    *,
    livello_rischio: str,
    azione: str,
    attore: str,
    contesto: str,
    dettaglio: str,
) -> None:
    if not callable(log_fn):
        return
    log_fn(
        "POLICY_ENGINE",
        livello_rischio,
        azione,
        dettaglio,
        utente_o_mittente=attore,
        contesto=contesto,
    )


def _applica_dlp_ricorsivo(
    valore: Any,
    destinatario: str,
    dlp_fn: Callable[[str, str], Dict[str, Any]],
) -> Any:
    if isinstance(valore, str):
        return dlp_fn(valore, destinatario)["testo_redatto"]
    if isinstance(valore, list):
        return [_applica_dlp_ricorsivo(item, destinatario, dlp_fn) for item in valore]
    if isinstance(valore, dict):
        return {k: _applica_dlp_ricorsivo(v, destinatario, dlp_fn) for k, v in valore.items()}
    return valore


def enforce_policy(
    *,
    engine: PolicyEngine,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    params: Optional[Dict[str, Any]] = None,
    delegation_chain: Optional[List[str]] = None,
    log_fn: Optional[Callable[..., None]] = None,
) -> PolicyDecision:
    """Valuta una richiesta tramite PolicyEngine e applica il blocco fail-closed."""
    req = PolicyRequest(
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        params=params or {},
        delegation_chain=delegation_chain or [agent_name],
    )

    try:
        decision = engine.evaluate(req)
    except Exception as exc:
        fallback = PolicyDecision(
            allowed=False,
            autonomy_level=AutonomyLevel.DENY,
            risk_score="CRITICO",
            reason=f"Errore durante la valutazione policy: {exc}",
            matched_rule="FAIL_CLOSED_EVAL_ERROR",
        )
        _emit_audit(
            log_fn,
            livello_rischio=fallback.risk_score,
            azione="POLICY_DENY",
            attore=user.username,
            contesto=f"agent={agent_name};tool={tool_name};ruolo={user.ruolo};reparto={user.reparto}",
            dettaglio=f"{fallback.matched_rule}: {fallback.reason}",
        )
        raise PolicyDeniedError(fallback, req) from exc

    contesto_str = (
        f"agent={agent_name};tool={tool_name};action={action_type};"
        f"ruolo={user.ruolo};reparto={user.reparto}"
    )

    if not decision.allowed or decision.autonomy_level == AutonomyLevel.DENY:
        _emit_audit(
            log_fn,
            livello_rischio=decision.risk_score,
            azione="POLICY_DENY",
            attore=user.username,
            contesto=contesto_str,
            dettaglio=f"{decision.matched_rule}: {decision.reason}",
        )
        raise PolicyDeniedError(decision, req)

    if decision.autonomy_level == AutonomyLevel.DUAL_APPROVAL:
        _emit_audit(
            log_fn,
            livello_rischio="ALTO",
            azione="DUAL_APPROVAL_REQUIRED",
            attore=user.username,
            contesto=contesto_str,
            dettaglio=f"{decision.matched_rule}: {decision.reason}",
        )
    elif decision.autonomy_level == AutonomyLevel.SINGLE_APPROVAL:
        _emit_audit(
            log_fn,
            livello_rischio=decision.risk_score,
            azione="SINGLE_APPROVAL_REQUIRED",
            attore=user.username,
            contesto=contesto_str,
            dettaglio=f"{decision.matched_rule}: {decision.reason}",
        )

    return decision


def execute_with_policy(
    *,
    engine: PolicyEngine,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    tool_fn: Callable[..., Any],
    params: Optional[Dict[str, Any]] = None,
    delegation_chain: Optional[List[str]] = None,
    approved: bool = False,
    dual_approved: Optional[bool] = None,
    apply_dlp: bool = True,
    log_fn: Optional[Callable[..., None]] = None,
    dlp_fn: Optional[Callable[[str, str], Dict[str, Any]]] = None,
) -> Any:
    """
    Full Policy Enforcement Point:
    1. Evaluate policy (fail-closed) once via `enforce_policy`.
    2. Enforce HITL gates:
       - `AUTO_EXECUTE`: always allowed.
       - `SINGLE_APPROVAL`: requires `approved` (or `dual_approved`).
       - `DUAL_APPROVAL`: requires `dual_approved` when explicitly provided, else falls back to `approved`.
    3. Execute `tool_fn` and apply recursive Output DLP when `apply_dlp=True`.
    """
    req = PolicyRequest(
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        params=params or {},
        delegation_chain=delegation_chain or [agent_name],
    )

    decision = enforce_policy(
        engine=engine,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        params=params,
        delegation_chain=delegation_chain,
        log_fn=log_fn,
    )

    if decision.autonomy_level == AutonomyLevel.DUAL_APPROVAL:
        is_dual_ok = approved if dual_approved is None else bool(dual_approved)
        if not is_dual_ok:
            raise ApprovalRequiredError(decision, req)
    elif decision.autonomy_level == AutonomyLevel.SINGLE_APPROVAL:
        if not (approved or bool(dual_approved)):
            raise ApprovalRequiredError(decision, req)

    risultato = tool_fn(**(params or {}))

    contesto_str = (
        f"agent={agent_name};tool={tool_name};action={action_type};"
        f"ruolo={user.ruolo};reparto={user.reparto}"
    )
    _emit_audit(
        log_fn,
        livello_rischio=decision.risk_score,
        azione="TOOL_EXECUTED",
        attore=user.username,
        contesto=contesto_str,
        dettaglio=f"{decision.matched_rule}: eseguito (approved={approved}, dual_approved={dual_approved})",
    )

    if apply_dlp:
        funzione_dlp = dlp_fn or ispeziona_output_dlp
        return _applica_dlp_ricorsivo(risultato, destinatario=user.username, dlp_fn=funzione_dlp)

    return risultato