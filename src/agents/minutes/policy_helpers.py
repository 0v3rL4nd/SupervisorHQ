"""Policy enforcement helpers for meeting minutes action executors."""

from __future__ import annotations

from typing import Optional

from src.agents.common import POLICY_ENGINE, resolve_user_by_username
from src.core.auth import CurrentUser
from src.core.db import registra_evento_sicurezza
from src.core.policy_pep import execute_with_policy
from src.core.security import ispeziona_output_dlp


def costruisci_utente_verbale(username: str, is_admin: bool) -> CurrentUser:
    """Resolve an employee username for minutes execution with multi-role assignments."""
    return resolve_user_by_username(
        username,
        default_department="Generale",
        jti_prefix="minutes",
        is_admin_fallback=is_admin,
    )


def esegui_con_policy_verbale(
    *,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    tool_fn,
    params: dict,
    approved: bool = True,
    dual_approved: Optional[bool] = None,
    apply_dlp: bool = True,
):
    """Execute a minutes tool action through a single PolicyEngine + PEP evaluation."""
    return execute_with_policy(
        engine=POLICY_ENGINE,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        tool_fn=tool_fn,
        params=params,
        delegation_chain=["minutes_agent", agent_name] if agent_name != "minutes_agent" else ["minutes_agent"],
        approved=approved,
        dual_approved=dual_approved,
        apply_dlp=apply_dlp,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )