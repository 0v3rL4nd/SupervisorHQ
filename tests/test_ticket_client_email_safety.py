"""Tests ensuring tickets created on behalf of customers NEVER send resolution emails to internal operators."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from src.agents.minutes import analyzer as min_analyzer
from src.agents.minutes import executors as min_exec
from src.agents.minutes.schemas import ActionItem, AnalisiVerbale
from src.api.server import app
from src.core.db import get_ticket_by_code, lista_dipendenti, salva_verbale_con_azioni
from src.core.security import crea_token
from src.tools.ticket_tools import apri_ticket


def _auth_header(username: str, ruolo: str) -> dict[str, str]:
    token = crea_token(username=username, ruolo=ruolo, ip_address="127.0.0.1")
    return {"Authorization": f"Bearer {token}"}


def test_minutes_ticket_action_uses_client_email_not_operator(isolated_db):
    rubrica = lista_dipendenti()
    analisi = AnalisiVerbale(
        titolo_verbale="Standup Supporto",
        riepilogo="Gestione guasto cliente.",
        action_items=[
            ActionItem(
                descrizione="Aprire ticket per cliente mario.rossi@clienteesterno.it: POS bloccato",
                responsabile="Giulia Bianchi",
                richiede_ticket=True,
                email_cliente="mario.rossi@clienteesterno.it",
                priorita_ticket="ALTA",
            ),
            ActionItem(
                descrizione="Aprire ticket tecnico senza email cliente indicata",
                responsabile="Giulia Bianchi",
                richiede_ticket=True,
                email_cliente=None,
                priorita_ticket="MEDIA",
            ),
        ],
    )

    actions = min_analyzer._build_action_items(analisi, rubrica, username="admin")
    assert len(actions) == 2

    # 1. Explicit customer email preserved; operator remains only the assignee
    assert actions[0]["tipo"] == "TICKET"
    assert actions[0]["assegnatario_username"] == "giulia.bianchi"
    assert actions[0]["payload"]["email_cliente"] == "mario.rossi@clienteesterno.it"

    # 2. Missing customer email stays empty (NEVER defaults to operator's email!)
    assert actions[1]["tipo"] == "TICKET"
    assert actions[1]["assegnatario_username"] == "giulia.bianchi"
    assert actions[1]["payload"]["email_cliente"] == ""


def test_exec_ticket_blocks_missing_or_operator_email_with_attention_state(isolated_db):
    salva_verbale_con_azioni(
        username="admin",
        titolo="Verbale Test",
        fonte="TESTO",
        testo_originale="Apri ticket guasto",
        riepilogo="Test",
        azioni=[
            {
                "tipo": "TICKET",
                "assegnatario_username": "giulia.bianchi",
                "agente_competente": "AGENTE_SUPPORTO",
                "descrizione": "Guasto POS",
                "payload": {"email_cliente": "", "problema": "Guasto POS", "priorita": "ALTA"},
            }
        ],
    )

    res = min_exec.esegui_azione_verbale(azione_id=1, username="admin", is_admin=True)
    assert res["stato"] == "ATTENZIONE"
    assert "EMAIL CLIENTE MANCANTE" in res["esito"]


def test_commit_ticket_resolution_blocks_internal_operator_email_and_allows_client_override(isolated_db):
    # Simulate a legacy ticket erroneously opened with an internal operator address
    tk = apri_ticket("giulia.bianchi@azienda.it", "POS bloccato in negozio", "ALTA")
    codice = tk["codice_ticket"]

    headers = _auth_header("admin", "admin")
    with TestClient(app) as client, patch("src.api.routers.tickets.invia_email", return_value="Email inviata (ID: ok)") as mock_send:
        # 1. Attempting to send reply to internal/operator email MUST be blocked (HTTP 400)
        r_block = client.post(
            f"/api/v1/amministrazione/ticket/{codice}/committa-risoluzione",
            headers=headers,
            json={
                "oggetto_email": f"[{codice}] Risoluzione",
                "risposta_cliente": "Gentile cliente, abbiamo risolto il problema.",
                "nuovo_stato": "CHIUSO",
                "invia_email_cliente": True,
            },
        )
        assert r_block.status_code == 400
        assert "interno/operatore" in r_block.json()["detail"].lower()
        assert mock_send.call_count == 0

        # 2. Providing the real customer email override succeeds, sends to customer, and updates ticket
        r_ok = client.post(
            f"/api/v1/amministrazione/ticket/{codice}/committa-risoluzione",
            headers=headers,
            json={
                "oggetto_email": f"[{codice}] Risoluzione",
                "risposta_cliente": "Gentile cliente, abbiamo risolto il problema.",
                "nuovo_stato": "CHIUSO",
                "invia_email_cliente": True,
                "email_destinatario": "cliente.vero@acme-esterno.it",
            },
        )
        assert r_ok.status_code == 200
        assert mock_send.call_count == 1
        assert mock_send.call_args.kwargs["destinatario"] == "cliente.vero@acme-esterno.it"

        updated = get_ticket_by_code(codice)
        assert updated is not None
        assert updated["email_cliente"] == "cliente.vero@acme-esterno.it"
        assert updated["stato"] == "CHIUSO"


def test_auto_resolves_client_email_from_problem_text_on_commit_and_exec(isolated_db):
    """Exact reproduction of TK-2026-003: operator Gmail stored on ticket, real client email inside problema."""
    from src.core.db import aggiorna_google_dipendente

    # Simulate admin having linked their personal Gmail as email_aziendale
    aggiorna_google_dipendente("admin", "tokens/admin_token.json", "looolawolf@gmail.com")

    # 1. Legacy ticket with operator's Gmail but real client email in `problema`
    tk = apri_ticket(
        "looolawolf@gmail.com",
        "Aprire un ticket ad alta priorità per il cliente 'supporto@clientegamma.it' riguardo al blocco dell'importazione massiva CSV.",
        "ALTA",
    )
    codice = tk["codice_ticket"]
    headers = _auth_header("admin", "admin")

    with TestClient(app) as client, patch("src.api.routers.tickets.invia_email", return_value="Email inviata (ID: auto)") as mock_send:
        # Committing even with the stale operator email MUST auto-resolve to supporto@clientegamma.it!
        r = client.post(
            f"/api/v1/amministrazione/ticket/{codice}/committa-risoluzione",
            headers=headers,
            json={
                "oggetto_email": f"[{codice}] Problema CSV",
                "risposta_cliente": "Gentile cliente, stiamo verificando l'importazione CSV.",
                "nuovo_stato": "IN_LAVORAZIONE",
                "invia_email_cliente": True,
                "email_destinatario": "looolawolf@gmail.com",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["destinatario_usato"] == "supporto@clientegamma.it"
        assert mock_send.call_count == 1
        assert mock_send.call_args.kwargs["destinatario"] == "supporto@clientegamma.it"

        healed = get_ticket_by_code(codice)
        assert healed is not None
        assert healed["email_cliente"] == "supporto@clientegamma.it"

    # 2. HITL _exec_ticket also auto-extracts real client email from problema when payload has operator email
    salva_verbale_con_azioni(
        username="admin",
        titolo="Verbale Auto-Resolve",
        fonte="TESTO",
        testo_originale="Ticket CSV",
        riepilogo="Test",
        azioni=[
            {
                "tipo": "TICKET",
                "assegnatario_username": "admin",
                "agente_competente": "AGENTE_SUPPORTO",
                "descrizione": "Blocco CSV per supporto@clientegamma.it",
                "payload": {
                    "email_cliente": "looolawolf@gmail.com",
                    "problema": "Aprire ticket per 'supporto@clientegamma.it' su importazione CSV.",
                    "priorita": "ALTA",
                },
            }
        ],
    )
    res = min_exec.esegui_azione_verbale(azione_id=1, username="admin", is_admin=True)
    assert res["stato"] == "ESEGUITA"
    assert "supporto@clientegamma.it" in res["esito"]
