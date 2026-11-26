from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock
import pytest

from src.core import database as db_mod
from src.core.auth import CurrentUser
from src.core.policy_engine import AutonomyLevel, PolicyEngine
from src.core.policy_pep import PolicyDeniedError, enforce_policy


@pytest.fixture
def policy_env(monkeypatch, tmp_path):
    db_file = tmp_path / "test_policy_audit.db"
    monkeypatch.setattr(db_mod, "DB_PATH", str(db_file))

    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE security_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            modulo TEXT NOT NULL,
            livello_rischio TEXT NOT NULL,
            azione TEXT NOT NULL,
            utente_o_mittente TEXT,
            contesto TEXT,
            dettaglio TEXT
        )
        """
    )
    conn.commit()
    conn.close()

    return {
        "engine": PolicyEngine(),
        "db_file": db_file,
        "admin": CurrentUser(username="admin", ruolo="admin", reparto="Direzione", jti="jti-a"),
        "manager": CurrentUser(username="marco.mgr", ruolo="manager", reparto="Amministrazione", jti="jti-m"),
        "operatore": CurrentUser(username="giulia.op", ruolo="operatore", reparto="Assistenza Tecnica", jti="jti-o"),
    }


def _count_audit(db_file, azione: str) -> int:
    with sqlite3.connect(str(db_file)) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM security_audit_log WHERE modulo = 'POLICY_ENGINE' AND azione = ?",
            (azione,),
        ).fetchone()[0]


def test_deny_unknown_tool_role_and_department(policy_env):
    engine = policy_env["engine"]
    db_file = policy_env["db_file"]

    with pytest.raises(PolicyDeniedError) as exc_unknown:
        enforce_policy(
            engine=engine,
            user=policy_env["admin"],
            agent_name="Supervisor",
            tool_name="shell_exec",
            action_type="execute",
            log_fn=db_mod.registra_evento_sicurezza,
        )
    assert exc_unknown.value.decision.matched_rule == "DEFAULT_DENY_UNKNOWN_TOOL"

    with pytest.raises(PolicyDeniedError) as exc_role:
        enforce_policy(
            engine=engine,
            user=policy_env["operatore"],
            agent_name="Contabilita",
            tool_name="invoice_create_or_update",
            action_type="create",
            params={"importo": 100.0},
            log_fn=db_mod.registra_evento_sicurezza,
        )
    assert exc_role.value.decision.matched_rule == "invoice_create_or_update:ROLE_CHECK"

    assert _count_audit(db_file, "POLICY_DENY") == 2


def test_fail_closed_on_engine_exception(policy_env):
    broken = MagicMock(spec=PolicyEngine)
    broken.evaluate.side_effect = RuntimeError("PDP crash")

    with pytest.raises(PolicyDeniedError) as exc:
        enforce_policy(
            engine=broken,
            user=policy_env["operatore"],
            agent_name="Supporto",
            tool_name="ticket_update",
            action_type="update",
            log_fn=db_mod.registra_evento_sicurezza,
        )

    assert exc.value.decision.autonomy_level == AutonomyLevel.DENY
    assert exc.value.decision.matched_rule == "FAIL_CLOSED_EVAL_ERROR"
    assert _count_audit(policy_env["db_file"], "POLICY_DENY") == 1


def test_dual_approval_escalation_and_audit(policy_env):
    engine = policy_env["engine"]
    db_file = policy_env["db_file"]

    dec = enforce_policy(
        engine=engine,
        user=policy_env["manager"],
        agent_name="Contabilita",
        tool_name="invoice_create_or_update",
        action_type="create",
        params={"importo": 2500.0},
        log_fn=db_mod.registra_evento_sicurezza,
    )
    assert dec.allowed is True
    assert dec.autonomy_level == AutonomyLevel.DUAL_APPROVAL
    assert dec.risk_score == "ALTO"
    assert _count_audit(db_file, "DUAL_APPROVAL_REQUIRED") == 1