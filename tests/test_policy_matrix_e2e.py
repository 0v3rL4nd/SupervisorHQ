"""End-to-end tests for Policy Matrix API RBAC, runtime PEP mutation, dynamic thresholds, and SIEM audit."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.core.auth import CurrentUser
from src.core.db import registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError, execute_with_policy
from src.core.security import ispeziona_output_dlp


@pytest.fixture
def policy_client(isolated_db):
    """Provide a FastAPI TestClient backed by a fresh isolated SQLite DB with full app lifespan."""
    with TestClient(app) as client:
        yield client


def _login(client: TestClient, username: str, password: str, fake_ip: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": fake_ip},
    )
    assert res.status_code == 200, f"Login failed for {username}: {res.text}"
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_policy_matrix_suite(policy_client: TestClient) -> None:
    hdr_admin = _login(policy_client, "admin", "Supervisor2026!", "10.0.0.1")
    hdr_soc = _login(policy_client, "sec.analyst", "Sicurezza2026!", "10.0.0.2")
    hdr_comm = _login(policy_client, "mario.rossi", "Commerciale2026!", "10.0.0.3")

    # 1. RBAC on /api/v1/amministrazione/policy
    r_comm = policy_client.get("/api/v1/amministrazione/policy", headers=hdr_comm)
    assert r_comm.status_code == 403

    r_soc_get = policy_client.get("/api/v1/amministrazione/policy", headers=hdr_soc)
    assert r_soc_get.status_code == 200
    assert len(r_soc_get.json()["dati"]) >= 16

    r_soc_put = policy_client.put(
        "/api/v1/amministrazione/policy/ticket_create",
        headers=hdr_soc,
        json={
            "allowed_roles": ["admin"],
            "allowed_agents": ["Supporto"],
            "allowed_departments": None,
            "base_autonomy": "DENY",
            "max_auto_amount": None,
        },
    )
    assert r_soc_put.status_code == 403

    r_soc_reset = policy_client.post("/api/v1/amministrazione/policy/reset", headers=hdr_soc)
    assert r_soc_reset.status_code == 403

    # 2. Invalid payload validation (HTTP 400)
    r_bad = policy_client.put(
        "/api/v1/amministrazione/policy/ticket_create",
        headers=hdr_admin,
        json={
            "allowed_roles": [],
            "allowed_agents": ["Supporto"],
            "base_autonomy": "AUTO_EXECUTE",
        },
    )
    assert r_bad.status_code == 400

    # 3. Runtime PEP mutation (AUTO_EXECUTE -> SINGLE_APPROVAL -> DENY)
    engine = PolicyEngine()
    operatore_supporto = CurrentUser(
        username="giulia.bianchi",
        ruolo="operatore",
        reparto="Assistenza Tecnica",
        jti="test-supporto",
    )

    esito_auto = execute_with_policy(
        engine=engine,
        user=operatore_supporto,
        agent_name="Supporto",
        tool_name="ticket_create",
        action_type="create",
        tool_fn=lambda **kw: {"codice_ticket": "TK-TEST-01"},
        params={"email_cliente": "cliente@test.it", "problema": "Errore login"},
        approved=False,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )
    assert esito_auto["codice_ticket"] == "TK-TEST-01"

    r_upd_single = policy_client.put(
        "/api/v1/amministrazione/policy/ticket_create",
        headers=hdr_admin,
        json={
            "allowed_roles": ["admin", "manager", "operatore"],
            "allowed_agents": ["Supporto", "ticket_resolution_agent", "minutes_agent"],
            "allowed_departments": None,
            "base_autonomy": "SINGLE_APPROVAL",
            "max_auto_amount": None,
        },
    )
    assert r_upd_single.status_code == 200

    with pytest.raises(ApprovalRequiredError) as exc_hitl:
        execute_with_policy(
            engine=engine,
            user=operatore_supporto,
            agent_name="Supporto",
            tool_name="ticket_create",
            action_type="create",
            tool_fn=lambda **kw: {"codice_ticket": "TK-TEST-02"},
            params={"email_cliente": "cliente@test.it", "problema": "Server down"},
            approved=False,
            log_fn=registra_evento_sicurezza,
            dlp_fn=ispeziona_output_dlp,
        )
    assert exc_hitl.value.decision.autonomy_level == AutonomyLevel.SINGLE_APPROVAL

    r_upd_deny = policy_client.put(
        "/api/v1/amministrazione/policy/ticket_create",
        headers=hdr_admin,
        json={
            "allowed_roles": ["admin", "manager", "operatore"],
            "allowed_agents": ["Supporto"],
            "allowed_departments": None,
            "base_autonomy": "DENY",
            "max_auto_amount": None,
        },
    )
    assert r_upd_deny.status_code == 200

    with pytest.raises(PolicyDeniedError):
        execute_with_policy(
            engine=engine,
            user=operatore_supporto,
            agent_name="Supporto",
            tool_name="ticket_create",
            action_type="create",
            tool_fn=lambda **kw: {"codice_ticket": "TK-TEST-03"},
            params={"email_cliente": "cliente@test.it", "problema": "Test deny"},
            approved=True,
            log_fn=registra_evento_sicurezza,
            dlp_fn=ispeziona_output_dlp,
        )

    # 4. Dynamic invoice threshold (max_auto_amount: 1000 -> 200 EUR)
    manager_contab = CurrentUser(
        username="elena.conti",
        ruolo="manager",
        reparto="Amministrazione",
        jti="test-contab",
    )

    r_upd_inv = policy_client.put(
        "/api/v1/amministrazione/policy/invoice_create_or_update",
        headers=hdr_admin,
        json={
            "allowed_roles": ["admin", "manager"],
            "allowed_agents": ["Contabilita", "minutes_agent"],
            "allowed_departments": ["Amministrazione", "Contabilità", "Direzione"],
            "base_autonomy": "SINGLE_APPROVAL",
            "max_auto_amount": 200.0,
        },
    )
    assert r_upd_inv.status_code == 200

    dec_350 = engine.evaluate(
        PolicyRequest(
            user=manager_contab,
            agent_name="Contabilita",
            tool_name="invoice_create_or_update",
            action_type="create",
            params={"importo": 350.0},
        )
    )
    assert dec_350.allowed is True
    assert dec_350.autonomy_level == AutonomyLevel.DUAL_APPROVAL

    # 5. Reset default & verify Mini-SIEM audit log
    r_reset = policy_client.post("/api/v1/amministrazione/policy/reset", headers=hdr_admin)
    assert r_reset.status_code == 200

    dec_post_reset = engine.evaluate(
        PolicyRequest(
            user=operatore_supporto,
            agent_name="Supporto",
            tool_name="ticket_create",
            action_type="create",
            params={},
        )
    )
    assert dec_post_reset.autonomy_level == AutonomyLevel.AUTO_EXECUTE

    r_audit = policy_client.get("/api/v1/amministrazione/sicurezza/audit?limite=20", headers=hdr_soc)
    assert r_audit.status_code == 200
    azioni_siem = {ev["azione"] for ev in r_audit.json()["dati"]}
    assert "POLICY_UPDATED" in azioni_siem
    assert "POLICY_RESET" in azioni_siem