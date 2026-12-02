from __future__ import annotations

import os
import sys
import tempfile

# 1. Isola il database SQLite su un file temporaneo PRIMA di importare l'app
_TMP_DB = tempfile.NamedTemporaryFile(prefix="shq_test_policy_", suffix=".db", delete=False)
_TMP_DB.close()
os.environ["SUPERVISOR_DB_PATH"] = _TMP_DB.name

# Assicura che la root del progetto sia nel PYTHONPATH
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from fastapi.testclient import TestClient

from src.api.server import app
from src.core.auth import CurrentUser
from src.core.database import registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError, execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

client = TestClient(app)


def _login(username: str, password: str, fake_ip: str) -> dict[str, str]:
    """Esegue login simulando IP distinti per non attivare il rate-limiter brute-force."""
    res = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": fake_ip},
    )
    assert res.status_code == 200, f"Login fallito per {username}: {res.text}"
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def run_all_tests() -> None:
    print("🧪 Avvio routine automatizzata Policy Matrix & PEP...\n")

    hdr_admin = _login("admin", "Supervisor2026!", "10.0.0.1")
    hdr_soc = _login("sec.analyst", "Sicurezza2026!", "10.0.0.2")
    hdr_comm = _login("mario.rossi", "Commerciale2026!", "10.0.0.3")

    # ------------------------------------------------------------------
    # TEST 1: RBAC sugli endpoint /api/v1/amministrazione/policy
    # ------------------------------------------------------------------
    r_comm = client.get("/api/v1/amministrazione/policy", headers=hdr_comm)
    assert r_comm.status_code == 403, f"Atteso 403 per Commerciale, ottenuto {r_comm.status_code}"

    r_soc_get = client.get("/api/v1/amministrazione/policy", headers=hdr_soc)
    assert r_soc_get.status_code == 200, f"SOC deve poter leggere la policy: {r_soc_get.text}"
    regole_iniziali = r_soc_get.json()["dati"]
    assert len(regole_iniziali) >= 16, "Seed Policy Matrix incompleto"

    r_soc_put = client.put(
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
    assert r_soc_put.status_code == 403, "Analista SOC non deve poter modificare la Policy Matrix"

    r_soc_reset = client.post("/api/v1/amministrazione/policy/reset", headers=hdr_soc)
    assert r_soc_reset.status_code == 403, "Analista SOC non deve poter resettare la Policy Matrix"
    print("✅ [TEST 1] Controlli RBAC API (Commerciale 403, SOC read-only 200/403) superati.")

    # ------------------------------------------------------------------
    # TEST 2: Validazione input errati su PUT policy (HTTP 400)
    # ------------------------------------------------------------------
    r_bad = client.put(
        "/api/v1/amministrazione/policy/ticket_create",
        headers=hdr_admin,
        json={
            "allowed_roles": [],
            "allowed_agents": ["Supporto"],
            "base_autonomy": "AUTO_EXECUTE",
        },
    )
    assert r_bad.status_code == 400, "Ruoli vuoti devono restituire 400"
    print("✅ [TEST 2] Validazione payload malformati (HTTP 400) superata.")

    # ------------------------------------------------------------------
    # TEST 3: Mutazione runtime ticket_create (AUTO -> SINGLE_APPROVAL -> DENY)
    # ------------------------------------------------------------------
    engine = PolicyEngine()
    operatore_supporto = CurrentUser(
        username="giulia.bianchi",
        ruolo="operatore",
        reparto="Assistenza Tecnica",
        jti="test-supporto",
    )

    # 3a. Stato iniziale: AUTO_EXECUTE -> esegue senza approvazione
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

    # 3b. Admin cambia ticket_create -> SINGLE_APPROVAL
    r_upd_single = client.put(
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

    bloccato_hitl = False
    try:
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
    except ApprovalRequiredError as exc:
        bloccato_hitl = exc.decision.autonomy_level == AutonomyLevel.SINGLE_APPROVAL
    assert bloccato_hitl, "PEP doveva sollevare ApprovalRequiredError dopo il cambio a SINGLE_APPROVAL"

    # 3c. Admin cambia ticket_create -> DENY
    r_upd_deny = client.put(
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

    negato_policy = False
    try:
        execute_with_policy(
            engine=engine,
            user=operatore_supporto,
            agent_name="Supporto",
            tool_name="ticket_create",
            action_type="create",
            tool_fn=lambda **kw: {"codice_ticket": "TK-TEST-03"},
            params={"email_cliente": "cliente@test.it", "problema": "Test deny"},
            approved=True,  # Anche con approved=True, DENY deve bloccare
            log_fn=registra_evento_sicurezza,
            dlp_fn=ispeziona_output_dlp,
        )
    except PolicyDeniedError:
        negato_policy = True
    assert negato_policy, "PEP doveva sollevare PolicyDeniedError dopo il cambio a DENY"
    print("✅ [TEST 3] Mutazione runtime PDP/PEP (AUTO_EXECUTE -> SINGLE_APPROVAL -> DENY) superata.")

    # ------------------------------------------------------------------
    # TEST 4: Soglia dinamica fatture (max_auto_amount: 1000 -> 200 EUR)
    # ------------------------------------------------------------------
    manager_contab = CurrentUser(
        username="elena.conti",
        ruolo="manager",
        reparto="Amministrazione",
        jti="test-contab",
    )

    r_upd_inv = client.put(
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
    assert dec_350.autonomy_level == AutonomyLevel.DUAL_APPROVAL, (
        f"Atteso DUAL_APPROVAL sopra nuova soglia 200€, ottenuto {dec_350.autonomy_level}"
    )
    print("✅ [TEST 4] Soglia dinamica fatture (350€ > 200€ -> DUAL_APPROVAL) superata.")

    # ------------------------------------------------------------------
    # TEST 5: Ripristino default & verifica eventi SIEM
    # ------------------------------------------------------------------
    r_reset = client.post("/api/v1/amministrazione/policy/reset", headers=hdr_admin)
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
    assert dec_post_reset.autonomy_level == AutonomyLevel.AUTO_EXECUTE, "Reset non ha ripristinato ticket_create"

    r_audit = client.get("/api/v1/amministrazione/sicurezza/audit?limite=20", headers=hdr_soc)
    assert r_audit.status_code == 200
    azioni_siem = {ev["azione"] for ev in r_audit.json()["dati"]}
    assert "POLICY_UPDATED" in azioni_siem, "Evento POLICY_UPDATED mancante nel Mini-SIEM"
    assert "POLICY_RESET" in azioni_siem, "Evento POLICY_RESET mancante nel Mini-SIEM"
    print("✅ [TEST 5] Reset Policy Matrix & Audit Log Mini-SIEM verificati.")

    print("\n🎉 TUTTI I 5 TEST AUTOMATIZZATI SUPERATI CON SUCCESSO!")


def test_policy_matrix_suite() -> None:
    """Entry point compatibile con pytest."""
    run_all_tests()


if __name__ == "__main__":
    try:
        run_all_tests()
    finally:
        if os.path.exists(_TMP_DB.name):
            try:
                os.remove(_TMP_DB.name)
            except OSError:
                pass