"""Unit tests for policy-protected KB tools (indexing, RBAC search + DLP, dual-approval deletion)."""

from __future__ import annotations

import pytest

from src.core import policy_engine as pe_mod
from src.core.policy_engine import AutonomyLevel, PolicyEngine, ToolPolicyRule
from src.core.policy_pep import PolicyDeniedError
from src.tools import kb_tools as kb_mod


@pytest.fixture
def kb_policy_engine(isolated_db) -> PolicyEngine:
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
    return PolicyEngine(rules=rules)


def test_index_denied_for_operatore_and_search_respects_rbac_and_dlp(kb_policy_engine, sample_users):
    safe_check = lambda txt, ctx="": {"sicuro": True}

    # Operator cannot index documents in KB
    with pytest.raises(PolicyDeniedError):
        kb_mod.tool_kb_index_document(
            nome_file="nota_op.md",
            titolo="Nota Operatore",
            testo="Appunto operativo",
            user=sample_users["operatore"],
            agent_name="Documenti",
            engine=kb_policy_engine,
            embed_fn=lambda _: None,
            security_check_fn=safe_check,
        )

    # Manager indexes a document containing a simulated secret to verify Output DLP
    res_idx = kb_mod.tool_kb_index_document(
        nome_file="runbook_admin.md",
        titolo="Runbook Amministrazione",
        testo="Configurazione test: SECRET_KEY=valore_segreto_test_12345 e procedura verifica pagamenti.",
        user=sample_users["manager"],
        agent_name="Documenti",
        classification="RISERVATO",
        allowed_roles=["admin", "manager"],
        allowed_departments=["Amministrazione"],
        engine=kb_policy_engine,
        embed_fn=lambda _: None,
        security_check_fn=safe_check,
    )
    assert res_idx.allowed is True
    assert res_idx.result.chunks_indexed >= 1

    # Operator cannot see the administration document
    search_op = kb_mod.tool_kb_search_rbac(
        query="verifica pagamenti SECRET_KEY",
        user=sample_users["operatore"],
        agent_name="Supporto",
        engine=kb_policy_engine,
        embed_fn=lambda _: None,
    )
    assert search_op.chunks == []

    # Manager sees it, with the secret redacted by Output DLP
    search_mgr = kb_mod.tool_kb_search_rbac(
        query="verifica pagamenti SECRET_KEY",
        user=sample_users["manager"],
        agent_name="Supervisor",
        engine=kb_policy_engine,
        embed_fn=lambda _: None,
    )
    assert len(search_mgr.chunks) == 1
    assert "valore_segreto_test_12345" not in search_mgr.formatted_context
    assert "ENV_SECRET_ASSIGNMENT" in search_mgr.dlp_violations


def test_delete_requires_admin_and_dual_approval_reason(kb_policy_engine, sample_users):
    safe_check = lambda txt, ctx="": {"sicuro": True}

    kb_mod.tool_kb_index_document(
        nome_file="bozza_obsoleta.md",
        titolo="Bozza Obsoleta",
        testo="Testo da rimuovere in sicurezza.",
        user=sample_users["admin"],
        agent_name="Documenti",
        engine=kb_policy_engine,
        embed_fn=lambda _: None,
        security_check_fn=safe_check,
    )

    # Manager is denied by PDP for kb_delete_document
    with pytest.raises(PolicyDeniedError):
        kb_mod.tool_kb_delete_document(
            nome_file="bozza_obsoleta.md",
            user=sample_users["manager"],
            agent_name="Documenti",
            conferma_critica=True,
            motivo_conferma="Tentativo cancellazione",
            engine=kb_policy_engine,
        )

    # Admin without valid reason is blocked by DUAL_APPROVAL guard
    with pytest.raises(ValueError):
        kb_mod.tool_kb_delete_document(
            nome_file="bozza_obsoleta.md",
            user=sample_users["admin"],
            agent_name="Documenti",
            conferma_critica=False,
            motivo_conferma="ok",
            engine=kb_policy_engine,
        )

    # With explicit confirmation and reason, deletion succeeds
    deleted = kb_mod.tool_kb_delete_document(
        nome_file="bozza_obsoleta.md",
        user=sample_users["admin"],
        agent_name="Documenti",
        conferma_critica=True,
        motivo_conferma="Documento superato da nuova policy interna",
        engine=kb_policy_engine,
    )
    assert deleted.deleted_chunks >= 1
