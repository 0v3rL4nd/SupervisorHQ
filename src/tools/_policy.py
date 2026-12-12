"""Shared single-pass Policy Enforcement Point wrapper for all domain tools."""

from __future__ import annotations

from typing import Any, Callable, Optional

from src.core.auth import CurrentUser
from src.core.db import registra_evento_sicurezza
from src.core.policy_engine import PolicyEngine
from src.core.policy_pep import execute_with_policy
from src.core.security import ispeziona_output_dlp

TOOL_POLICY_ENGINE = PolicyEngine()


def run_protected_tool(
    *,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    tool_fn: Callable[..., Any],
    params: dict[str, Any],
    approved: bool = False,
    dual_approved: Optional[bool] = None,
    apply_dlp: bool = True,
    engine: Optional[PolicyEngine] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> Any:
    """Execute a domain tool through a single PolicyEngine + PEP evaluation with audit and optional DLP."""
    return execute_with_policy(
        engine=engine or TOOL_POLICY_ENGINE,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        tool_fn=tool_fn,
        params=params,
        delegation_chain=[agent_name],
        approved=approved,
        dual_approved=dual_approved,
        apply_dlp=apply_dlp,
        log_fn=log_fn,
        dlp_fn=ispeziona_output_dlp,
    )
