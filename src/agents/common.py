"""Shared utilities, PolicyEngine singleton, user resolution, and LLM helpers for all agents."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional, TypeVar

from pydantic import BaseModel

from src.core.auth import CurrentUser, RoleAssignment
from src.core.config import normalize_role
from src.core.db import ottieni_assegnazioni_dipendente, ottieni_dipendente
from src.core.llm_router import genera_risposta_llm
from src.core.policy_engine import PolicyEngine
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError
from src.core.state import PraticaUfficioState

logger = logging.getLogger(__name__)

POLICY_ENGINE = PolicyEngine()

TModel = TypeVar("TModel", bound=BaseModel)


def _load_role_assignments(username: str, fallback_role: str, fallback_dept: str) -> list[RoleAssignment]:
    """Load multi-role assignments for a user from SQLite with safe fallback."""
    try:
        rows = ottieni_assegnazioni_dipendente(username)
    except Exception:
        rows = []
    if rows:
        return [
            RoleAssignment(
                ruolo=normalize_role(r.get("ruolo")),
                reparto=(r.get("reparto") or fallback_dept).strip(),
            )
            for r in rows
        ]
    return [RoleAssignment(ruolo=fallback_role, reparto=fallback_dept)]


def resolve_user_by_username(
    username: Optional[str],
    *,
    default_department: str,
    jti_prefix: str,
    default_username: str = "sistema_pratiche",
    is_admin_fallback: bool = False,
) -> CurrentUser:
    """Resolve an employee username from SQLite into a normalized `CurrentUser` (fail-safe non-admin)."""
    candidate = (username or "").strip()
    if candidate:
        dip = ottieni_dipendente(candidate)
        if dip:
            raw_role = (dip.get("ruolo") or "").strip()
            fallback_role = "admin" if is_admin_fallback else "operatore"
            norm_role = normalize_role(raw_role) if raw_role else fallback_role
            dept = (dip.get("reparto") or default_department).strip()
            assignments = _load_role_assignments(dip["username"], norm_role, dept)
            return CurrentUser(
                username=dip["username"],
                ruolo=norm_role,
                reparto=dept,
                jti=f"{jti_prefix}:{dip['username']}",
                assegnazioni=assignments,
            )

    fallback_role = "admin" if is_admin_fallback else "operatore"
    uname = candidate or default_username
    return CurrentUser(
        username=uname,
        ruolo=fallback_role,
        reparto=default_department,
        jti=f"{jti_prefix}:{uname}",
        assegnazioni=[RoleAssignment(ruolo=fallback_role, reparto=default_department)],
    )


def resolve_state_user(
    state: PraticaUfficioState,
    *,
    default_department: str,
    jti_prefix: str,
) -> CurrentUser:
    """Extract or resolve `CurrentUser` from a LangGraph `PraticaUfficioState` with role normalization."""
    state_user = state.get("utente_corrente")
    if isinstance(state_user, CurrentUser):
        return state_user

    candidate = (
        state.get("operatore_username")
        or state.get("assegnatario_username")
        or ""
    ).strip()
    return resolve_user_by_username(
        candidate or None,
        default_department=default_department,
        jti_prefix=jti_prefix,
        default_username=(state.get("mittente") or "sistema_pratiche"),
    )


def format_policy_error(exc: PolicyDeniedError | ApprovalRequiredError) -> str:
    """Format a PEP exception into the standard Italian department outcome message."""
    if isinstance(exc, ApprovalRequiredError):
        return (
            f"HITL_RICHIESTA [{exc.decision.autonomy_level.value} | Rischio {exc.decision.risk_score}]: "
            f"{exc.decision.reason}"
        )
    return (
        f"POLICY_NEGATA [{exc.decision.matched_rule} | Rischio {exc.decision.risk_score}]: "
        f"{exc.decision.reason}"
    )


def call_structured_llm(
    *,
    prompt: str,
    schema_cls: type[TModel],
    complexity: str = "medium",
    caller: str = "agent",
    username: str = "sistema",
) -> TModel:
    """Invoke the LLM Router in JSON mode and validate the response against a Pydantic model."""
    resp = genera_risposta_llm(
        prompt=prompt,
        complexity=complexity,
        json_mode=True,
        caller=caller,
        username=username,
    )
    return schema_cls.model_validate_json(resp.content)


def run_peer_specialist(
    *,
    prompt: str,
    caller: str,
    allowed_peers: set[str],
    default_response: str,
    fallback_response: str,
    fallback_data: dict[str, Any],
    data_builder: Callable[[dict[str, Any]], dict[str, Any]],
    username: str = "sistema",
    complexity: str = "medium",
) -> dict[str, Any]:
    """Execute a peer-specialist LLM call with JSON parsing, peer allowlist validation, and safe fallback."""
    try:
        resp = genera_risposta_llm(
            prompt=prompt,
            complexity=complexity,
            json_mode=True,
            caller=caller,
            username=username,
        )
        parsed = json.loads(resp.content)
        peer = parsed.get("consulto_peer")
        if not isinstance(peer, dict) or peer.get("a_agente") not in allowed_peers:
            peer = None
        return {
            "risposta": str(parsed.get("risposta") or default_response),
            "dati": data_builder(parsed),
            "consulto_peer": peer,
        }
    except Exception as exc:
        logger.warning("Peer specialist '%s' fell back after error: %s", caller, exc)
        return {
            "risposta": fallback_response,
            "dati": fallback_data,
            "consulto_peer": None,
        }
