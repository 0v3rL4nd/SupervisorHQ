"""Regression test suite verifying all bugs fixed across refactoring blocks M1-M10."""

from __future__ import annotations

import base64
import inspect
import time
from datetime import datetime

import pytest

from src.agents import operations_agent, security_agent
from src.agents.minutes import executors as minutes_exec
from src.agents.minutes.analyzer import _build_catalog_actions
from src.agents.minutes.schemas import AnalisiVerbale, OperazioneCatalogo
from src.core.db import salva_verbale_con_azioni
from src.core.google_auth import create_oauth_state, verify_oauth_state
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import ApprovalRequiredError, execute_with_policy
from src.core.security.fs_sandbox import resolve_safe_docs_path
from src.services.audit_export import build_audit_csv_export, sanitize_csv_cell
from src.tools import billing_tools, calendar_tools, email_tools, sales_tools
from src.workflow import peer_orchestrator


# ---------------------------------------------------------------------------
# Bug #1 (M5): Minutes analyzer preserves AGGIORNA / normalizes MODIFICA
# ---------------------------------------------------------------------------
def test_minutes_catalog_actions_preserve_aggiorna_and_soluzione_id():
    analisi = AnalisiVerbale(
        titolo_verbale="Revisione listino",
        riepilogo="Aggiornamento prezzi catalogo.",
        operazioni_catalogo=[
            OperazioneCatalogo(azione="AGGIORNA", soluzione_id=7, titolo="Suite Pro", prezzo="€ 399 / mese"),
            OperazioneCatalogo(azione="ELIMINA", soluzione_id=9, titolo="Suite Legacy", prezzo="€ 199 / mese"),
            OperazioneCatalogo(azione="CREA", soluzione_id=99, titolo="Nuovo Add-on", prezzo="€ 99 / mese"),
        ],
    )

    actions = _build_catalog_actions(analisi, rubrica=[], username="admin")
    assert len(actions) == 3

    assert actions[0]["payload"]["azione"] == "AGGIORNA"
    assert actions[0]["payload"]["soluzione_id"] == 7

    assert actions[1]["payload"]["azione"] == "ELIMINA"
    assert actions[1]["payload"]["soluzione_id"] == 9

    assert actions[2]["payload"]["azione"] == "CREA"
    assert actions[2]["payload"]["soluzione_id"] is None


# ---------------------------------------------------------------------------
# Bug #2 (M5/M6): Agenda allowed in record_delete & calendar_tools default agent
# ---------------------------------------------------------------------------
def test_record_delete_allows_agenda_and_calendar_tool_defaults_to_agenda(isolated_db, sample_users):
    sig = inspect.signature(calendar_tools.cancella_appuntamento_protetto)
    assert sig.parameters["agent_name"].default == "Agenda"

    engine = PolicyEngine()
    dec = engine.evaluate(
        PolicyRequest(
            user=sample_users["admin"],
            agent_name="Agenda",
            tool_name="record_delete",
            action_type="delete",
            params={"email_cliente": "cliente@example.com"},
        )
    )
    assert dec.allowed is True
    assert dec.autonomy_level == AutonomyLevel.DUAL_APPROVAL


# ---------------------------------------------------------------------------
# Bug #3 (M5): Fail-closed RBAC on security/operations/peer_orchestrator
# ---------------------------------------------------------------------------
def test_fail_closed_rbac_for_specialist_agents(isolated_db, sample_users, monkeypatch):
    # 1. Security agent: None and non-SOC operator must be denied SIEM telemetry
    assert security_agent._can_read_soc_telemetry(None) is False
    assert security_agent._can_read_soc_telemetry(sample_users["operatore"]) is False
    assert security_agent._can_read_soc_telemetry(sample_users["soc_analyst"]) is True
    assert security_agent._can_read_soc_telemetry(sample_users["admin"]) is True

    # 2. Operations agent: user=None must receive zero tickets and zero minutes (fail-closed)
    captured_ops_prompts: list[str] = []
    monkeypatch.setattr(
        operations_agent,
        "lista_tutti_ticket",
        lambda: [{"codice_ticket": "TCK-SECRET", "stato": "APERTO", "problema": "Riservato"}],
    )
    monkeypatch.setattr(
        operations_agent,
        "run_peer_specialist",
        lambda **kw: (captured_ops_prompts.append(kw["prompt"]) or {"risposta": "ok", "dati": {}, "consulto_peer": None}),
    )
    operations_agent.esegui_analisi_operativa("Mostra stato ticket", user=None)
    assert captured_ops_prompts
    assert "TCK-SECRET" not in captured_ops_prompts[0]

    # 3. Peer orchestrator: user=None and cross-department user must NOT see billing/support records
    captured_peer_prompts: list[str] = []
    monkeypatch.setattr(
        peer_orchestrator,
        "ottieni_tutte_le_fatture",
        lambda: [{"numero_fattura": "F-2026/SECRET", "importo": 9999.0}],
    )
    monkeypatch.setattr(
        peer_orchestrator,
        "lista_tutti_ticket",
        lambda: [{"codice_ticket": "TCK-999", "problema": "Bug interno"}],
    )
    monkeypatch.setattr(
        peer_orchestrator,
        "run_peer_specialist",
        lambda **kw: (captured_peer_prompts.append(kw["prompt"]) or {"risposta": "ok", "dati": {}, "consulto_peer": None}),
    )

    res_fin_none = peer_orchestrator._esegui_agente_dominio("AGENTE_CONTABILITA", "Elenca fatture", {}, user=None)
    res_fin_op = peer_orchestrator._esegui_agente_dominio(
        "AGENTE_CONTABILITA", "Elenca fatture", {}, user=sample_users["operatore"]
    )
    res_sup_none = peer_orchestrator._esegui_agente_dominio("AGENTE_SUPPORTO", "Elenca ticket", {}, user=None)

    # Hard fail-closed: unauthorized specialist agents are blocked before any LLM prompt is constructed
    assert captured_peer_prompts == []
    for res in (res_fin_none, res_fin_op, res_sup_none):
        assert res["dati"].get("autorizzato") is False
        assert "F-2026/SECRET" not in str(res)
        assert "TCK-999" not in str(res)


# ---------------------------------------------------------------------------
# Bug #4 (M5): Ownership check on verifica_slot_azione_verbale
# ---------------------------------------------------------------------------
def test_verifica_slot_azione_verbale_enforces_ownership(isolated_db):
    salva_verbale_con_azioni(
        username="admin",
        titolo="Standup Tecnico",
        fonte="TESTO",
        testo_originale="Riunione di Mario domani alle 10",
        riepilogo="Standup",
        azioni=[
            {
                "tipo": "RIUNIONE",
                "assegnatario_username": "mario.rossi",
                "agente_competente": "Agenda",
                "descrizione": "Standup",
                "payload": {"titolo": "Standup", "data_ora_iso": "2026-12-15T10:00:00", "durata_minuti": 30},
            }
        ],
    )
    # Action ID 1 belongs to mario.rossi; another non-admin user must be denied
    with pytest.raises(PermissionError):
        minutes_exec.verifica_slot_azione_verbale(azione_id=1, username="giulia.op", is_admin=False)


# ---------------------------------------------------------------------------
# M5: Dual approval enforcement in execute_with_policy
# ---------------------------------------------------------------------------
def test_pep_requires_dual_approved_for_dual_approval_rules(isolated_db, sample_users):
    engine = PolicyEngine()

    # Single approval alone must NOT bypass DUAL_APPROVAL
    with pytest.raises(ApprovalRequiredError) as exc:
        execute_with_policy(
            engine=engine,
            user=sample_users["manager"],
            agent_name="Contabilita",
            tool_name="invoice_create_or_update",
            action_type="create",
            tool_fn=lambda **kw: "OK",
            params={"importo": 2500.0},
            approved=True,
            dual_approved=False,
        )
    assert exc.value.decision.autonomy_level == AutonomyLevel.DUAL_APPROVAL

    # With dual_approved=True, execution succeeds
    res = execute_with_policy(
        engine=engine,
        user=sample_users["manager"],
        agent_name="Contabilita",
        tool_name="invoice_create_or_update",
        action_type="create",
        tool_fn=lambda **kw: "OK",
        params={"importo": 2500.0},
        approved=True,
        dual_approved=True,
    )
    assert res == "OK"


# ---------------------------------------------------------------------------
# M6: Italian amount parsing, nested MIME extraction, fs_sandbox, dynamic year
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("€ 1.200,50", 1200.50),
        ("1.200", 1200.0),
        ("500,00", 500.0),
        ("1200.50", 1200.50),
        ("EUR 2.500,75", 2500.75),
        (350, 350.0),
    ],
)
def test_parse_italian_amount_formats(raw, expected):
    assert billing_tools.parse_italian_amount(raw) == pytest.approx(expected)


def test_email_find_plain_text_part_handles_nested_multipart():
    encoded_body = base64.urlsafe_b64encode("Corpo email annidato in multipart.".encode("utf-8")).decode("ascii")
    nested_payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/html", "body": {"data": ""}},
                    {"mimeType": "text/plain", "body": {"data": encoded_body}},
                ],
            }
        ],
    }
    assert email_tools._find_plain_text_part(nested_payload) == "Corpo email annidato in multipart."


def test_fs_sandbox_blocks_traversal_dotfiles_and_disallowed_extensions(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")

    allowed_file = docs / "listino.pdf"
    allowed_file.write_bytes(b"%PDF-1.7\n")
    dotfile = docs / ".env"
    dotfile.write_text("SECRET=1", encoding="utf-8")
    exe_file = docs / "payload.exe"
    exe_file.write_bytes(b"MZ")

    assert resolve_safe_docs_path("listino.pdf", docs_dir=str(docs), allowed_extensions={".pdf"}) == str(
        allowed_file.resolve()
    )
    assert resolve_safe_docs_path("../secret.txt", docs_dir=str(docs)) is None
    assert resolve_safe_docs_path(str(secret), docs_dir=str(docs)) is None
    assert resolve_safe_docs_path(".env", docs_dir=str(docs), block_dotfiles=True) is None
    assert resolve_safe_docs_path("payload.exe", docs_dir=str(docs), allowed_extensions={".pdf", ".txt"}) is None


def test_genera_codici_licenza_uses_current_year():
    current_year = str(datetime.now().year)
    codes = sales_tools.genera_codici_licenza(3)
    assert len(codes) == 3
    assert len(set(codes)) == 3
    for code in codes:
        assert code.startswith(f"SHQ-{current_year}-")


# ---------------------------------------------------------------------------
# M8: OAuth2 HMAC CSRF state & CSV formula injection sanitization
# ---------------------------------------------------------------------------
def test_oauth_state_roundtrip_tamper_and_expiry(monkeypatch):
    state = create_oauth_state("marco.mgr")
    assert verify_oauth_state(state) == "marco.mgr"

    # Tampered signature must fail
    payload_b64, sig = state.rsplit(".", 1)
    tampered = f"{payload_b64}.{'0' * len(sig)}"
    with pytest.raises(ValueError):
        verify_oauth_state(tampered)

    # Expired state must fail
    old_time = time.time() - 3600
    monkeypatch.setattr("src.core.google_auth.time.time", lambda: old_time)
    expired_state = create_oauth_state("marco.mgr")
    monkeypatch.undo()
    with pytest.raises(ValueError):
        verify_oauth_state(expired_state, max_age_seconds=600)


def test_audit_csv_export_neutralizes_formula_injection():
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-2+3") == "'-2+3"
    assert sanitize_csv_cell("@SUM(A1:A5)") == "'@SUM(A1:A5)"
    assert sanitize_csv_cell("normal text") == "normal text"

    csv_out = build_audit_csv_export(
        [
            {
                "id": 1,
                "timestamp": "2026-12-12T10:00:00",
                "modulo": "FIREWALL",
                "livello_rischio": "ALTO",
                "azione": "BLOCCATO",
                "utente_o_mittente": "=HYPERLINK(\"http://evil\")",
                "contesto": "chat",
                "dettaglio": "+cmd()",
            }
        ]
    )
    assert "'=HYPERLINK" in csv_out
    assert "'+cmd()" in csv_out


# ---------------------------------------------------------------------------
# Regression: LLM echoing JSON Schema `{"properties": {...}}` wrapper on ticket resolution
# ---------------------------------------------------------------------------
def test_parse_structured_json_unwraps_schema_properties_wrapper(isolated_db, monkeypatch):
    import json
    from src.agents import ticket_resolution_agent as tra
    from src.core.llm_router import LLMResponse

    wrapped_json = json.dumps(
        {
            "properties": {
                "diagnosi": "Timeout connessione database.",
                "piano_azione": "Riavviare il servizio e verificare i log.",
                "oggetto_email": "[TCK-42] Aggiornamento assistenza",
                "risposta_cliente": "Gentile cliente, stiamo verificando la connessione.",
                "stato_suggerito": "in_lavorazione",
            }
        }
    )

    monkeypatch.setattr(tra, "analizza_sicurezza_testo", lambda txt, contesto="": {"sicuro": True, "livello_rischio": "BASSO", "motivo": ""})
    monkeypatch.setattr(
        tra,
        "genera_risposta_llm",
        lambda **kw: LLMResponse(
            content=f"```json\n{wrapped_json}\n```",
            provider="ollama",
            model="mock",
            complexity="medium",
            latency_ms=5,
        ),
    )

    bozza = tra.genera_bozza_risoluzione_ticket(
        {
            "codice_ticket": "TCK-42",
            "email_cliente": "cliente@example.com",
            "problema": "Errore di connessione intermittente",
            "priorita": "ALTA",
            "stato": "APERTO",
        },
        username="giulia.bianchi",
    )
    assert bozza["bloccato_firewall"] is False
    assert bozza["bloccato_policy"] is False
    assert bozza["diagnosi"] == "Timeout connessione database."
    assert bozza["stato_suggerito"] == "IN_LAVORAZIONE"
