from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from src.core.auth import CurrentUser
from src.core.policy_engine import (
    AutonomyLevel,
    PolicyDecision,
    PolicyEngine,
    PolicyRequest,
)


class PolicyDeniedError(PermissionError):
    """Eccezione sollevata quando il PolicyEngine nega deterministicamente un'operazione."""

    def __init__(self, decision: PolicyDecision, request: PolicyRequest) -> None:
        self.decision = decision
        self.request = request
        super().__init__(f"[{decision.matched_rule}] {decision.reason}")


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

    return decision