"""Unit tests for PolicyEngine PDP evaluation, fail-closed PEP, and dual-approval escalation."""

from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock

import pytest

from src.core import db as db_mod
from src.core.policy_engine import AutonomyLevel, PolicyEngine
from src.core.policy_pep import PolicyDeniedError, enforce_policy


def _count_audit(db_file, azione: str) -> int:
    with sqlite3.connect(str(db_file)) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM security_audit_log WHERE modulo = 'POLICY_ENGINE' AND azione = ?",
            (azione,),
        ).fetchone()[0]


def test_deny_unknown_tool_role_and_department(isolated_db, sample_users):
    engine = PolicyEngine()

    with pytest.raises(PolicyDeniedError) as exc_unknown:
        enforce_policy(
            engine=engine,
            user=sample_users["admin"],
            agent_name="Supervisor",
            tool_name="shell_exec",
            action_type="execute",
            log_fn=db_mod.registra_evento_sicurezza,
        )
    assert exc_unknown.value.decision.matched_rule == "DEFAULT_DENY_UNKNOWN_TOOL"

    with pytest.raises(PolicyDeniedError) as exc_role:
        enforce_policy(
            engine=engine,
            user=sample_users["operatore"],
            agent_name="Contabilita",
            tool_name="invoice_create_or_update",
            action_type="create",
            params={"importo": 100.0},
            log_fn=db_mod.registra_evento_sicurezza,
        )
    assert exc_role.value.decision.matched_rule == "invoice_create_or_update:ROLE_CHECK"

    assert _count_audit(isolated_db, "POLICY_DENY") == 2


def test_fail_closed_on_engine_exception(isolated_db, sample_users):
    broken = MagicMock(spec=PolicyEngine)
    broken.evaluate.side_effect = RuntimeError("PDP crash")

    with pytest.raises(PolicyDeniedError) as exc:
        enforce_policy(
            engine=broken,
            user=sample_users["operatore"],
            agent_name="Supporto",
            tool_name="ticket_update",
            action_type="update",
            log_fn=db_mod.registra_evento_sicurezza,
        )

    assert exc.value.decision.autonomy_level == AutonomyLevel.DENY
    assert exc.value.decision.matched_rule == "FAIL_CLOSED_EVAL_ERROR"
    assert _count_audit(isolated_db, "POLICY_DENY") == 1


def test_dual_approval_escalation_and_audit(isolated_db, sample_users):
    engine = PolicyEngine()

    dec = enforce_policy(
        engine=engine,
        user=sample_users["manager"],
        agent_name="Contabilita",
        tool_name="invoice_create_or_update",
        action_type="create",
        params={"importo": 2500.0},
        log_fn=db_mod.registra_evento_sicurezza,
    )
    assert dec.allowed is True
    assert dec.autonomy_level == AutonomyLevel.DUAL_APPROVAL
    assert dec.risk_score == "ALTO"
    assert _count_audit(isolated_db, "DUAL_APPROVAL_REQUIRED") == 1
