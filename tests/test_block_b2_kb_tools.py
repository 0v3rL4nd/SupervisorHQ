from __future__ import annotations

import sqlite3
import pytest

from src.core import database as db_mod
from src.core import policy_engine as pe_mod
from src.core import rbac_rag as rag_mod
from src.core.auth import CurrentUser
from src.core.policy_engine import AutonomyLevel, PolicyEngine, ToolPolicyRule
from src.core.policy_pep import PolicyDeniedError
from src.tools import kb_tools as kb_mod
from src.core import rbac_rag as _rag

recupera_contesto_rag = getattr(_rag, "recupera_contesto_rag", None)
if recupera_contesto_rag is None:
    raise ImportError("Definire 'recupera_contesto_rag' in src/core/rbac_rag.py prima di eseguire kb_tools.")


@pytest.fixture
def b2_env(monkeypatch, tmp_path):
    db_file = tmp_path / "test_b2_kb_tools.db"

    def _open_conn() -> sqlite3.Connection:
        c = sqlite3.connect(str(db_file))
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(rag_mod, "get_connection", _open_conn)
    monkeypatch.setattr(kb_mod, "get_connection", _open_conn)

    conn = _open_conn()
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
    rag_mod.init_rag_tables(conn)
    conn.commit()
    conn.close()

    rules = dict(pe_mod.POLICY_MATRIX)
    rules["kb_search_rbac"] = ToolPolicyRule(
        tool_name="kb_search_rbac",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supervisor", "Documenti", "Supporto"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    )
    rules["kb_index_document"] = ToolPolicyRule(
        tool_name="kb_index_document",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Documenti", "Supervisor"},
        allowed_departments={"Direzione", "Amministrazione", "Assistenza Tecnica"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    )
    rules["kb_delete_document"] = ToolPolicyRule(
        tool_name="kb_delete_document",
        allowed_roles={"admin"},
        allowed_agents={"Documenti", "Supervisor"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    )

    return {
        "engine": PolicyEngine(rules=rules),
        "db_file": db_file,
        "admin": CurrentUser(username="admin", ruolo="admin", reparto="Direzione", jti="jti-admin"),
        "manager": CurrentUser(username="marco.mgr", ruolo="manager", reparto="Amministrazione", jti="jti-mgr"),
        "operatore": CurrentUser(username="giulia.op", ruolo="operatore", reparto="Assistenza Tecnica", jti="jti-op"),
    }


def test_index_denied_for_operatore_and_search_respects_rbac_and_dlp(b2_env):
    engine = b2_env["engine"]
    safe_check = lambda txt, ctx="": {"sicuro": True}

    # L'operatore non può indicizzare documenti nella KB
    with pytest.raises(PolicyDeniedError):
        kb_mod.tool_kb_index_document(
            nome_file="nota_op.md",
            titolo="Nota Operatore",
            testo="Appunto operativo",
            user=b2_env["operatore"],
            agent_name="Documenti",
            engine=engine,
            embed_fn=lambda _: None,
            security_check_fn=safe_check,
        )

    # Il manager indicizza un documento con un segreto simulato per verificare anche l'Output DLP
    res_idx = kb_mod.tool_kb_index_document(
        nome_file="runbook_admin.md",
        titolo="Runbook Amministrazione",
        testo="Configurazione test: SECRET_KEY=valore_segreto_test_12345 e procedura verifica pagamenti.",
        user=b2_env["manager"],
        agent_name="Documenti",
        classification="RISERVATO",
        allowed_roles=["admin", "manager"],
        allowed_departments=["Amministrazione"],
        engine=engine,
        embed_fn=lambda _: None,
        security_check_fn=safe_check,
    )
    assert res_idx.allowed is True
    assert res_idx.result.chunks_indexed >= 1

    # L'operatore non vede il documento amministrativo
    search_op = kb_mod.tool_kb_search_rbac(
        query="verifica pagamenti SECRET_KEY",
        user=b2_env["operatore"],
        agent_name="Supporto",
        engine=engine,
        embed_fn=lambda _: None,
    )
    assert search_op.chunks == []

    # Il manager lo vede, ma il segreto viene redatto dall'Output DLP
    search_mgr = kb_mod.tool_kb_search_rbac(
        query="verifica pagamenti SECRET_KEY",
        user=b2_env["manager"],
        agent_name="Supervisor",
        engine=engine,
        embed_fn=lambda _: None,
    )
    assert len(search_mgr.chunks) == 1
    assert "valore_segreto_test_12345" not in search_mgr.formatted_context
    assert "ENV_SECRET_ASSIGNMENT" in search_mgr.dlp_violations


def test_delete_requires_admin_and_dual_approval_reason(b2_env):
    engine = b2_env["engine"]
    safe_check = lambda txt, ctx="": {"sicuro": True}

    kb_mod.tool_kb_index_document(
        nome_file="bozza_obsoleta.md",
        titolo="Bozza Obsoleta",
        testo="Testo da rimuovere in sicurezza.",
        user=b2_env["admin"],
        agent_name="Documenti",
        engine=engine,
        embed_fn=lambda _: None,
        security_check_fn=safe_check,
    )

    # Un manager viene negato dal PDP per kb_delete_document
    with pytest.raises(PolicyDeniedError):
        kb_mod.tool_kb_delete_document(
            nome_file="bozza_obsoleta.md",
            user=b2_env["manager"],
            agent_name="Documenti",
            conferma_critica=True,
            motivo_conferma="Tentativo cancellazione",
            engine=engine,
        )

    # Un admin senza motivazione valida viene bloccato dal controllo DUAL_APPROVAL
    with pytest.raises(ValueError):
        kb_mod.tool_kb_delete_document(
            nome_file="bozza_obsoleta.md",
            user=b2_env["admin"],
            agent_name="Documenti",
            conferma_critica=False,
            motivo_conferma="ok",
            engine=engine,
        )

    # Con conferma e motivazione valida, la cancellazione va a buon fine
    deleted = kb_mod.tool_kb_delete_document(
        nome_file="bozza_obsoleta.md",
        user=b2_env["admin"],
        agent_name="Documenti",
        conferma_critica=True,
        motivo_conferma="Documento superato da nuova policy interna",
        engine=engine,
    )
    assert deleted.deleted_chunks >= 1