"""Tests enforcing RBAC competence-area isolation across internal employee chat and peer orchestration."""

from __future__ import annotations

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.server import app
from src.core.capabilities import (
    ottieni_agenti_autorizzati_utente,
    ottieni_tipi_hitl_autorizzati,
    verifica_competenza_chat,
)
from src.core.db import lista_eventi_sicurezza
from src.core.security import crea_token
from src.services.multimodal_chat_service import PropostaAzioneChat
from src.workflow import peer_orchestrator


def _auth_header(username: str, ruolo: str) -> dict[str, str]:
    token = crea_token(username=username, ruolo=ruolo, ip_address="127.0.0.1")
    return {"Authorization": f"Bearer {token}"}


def _parse_sse_frames(raw_text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        evt = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                evt = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            frames.append((evt, json.loads("\n".join(data_lines))))
    return frames


def test_verifica_competenza_chat_domain_boundaries(sample_users):
    support = sample_users["operatore"]  # Assistenza Tecnica
    soc = sample_users["soc_analyst"]    # Sicurezza
    finance = sample_users["manager"]    # Amministrazione
    admin = sample_users["admin"]

    # Support operator denied SIEM, SOC, Policy Matrix, Billing, Users Admin
    for forbidden_q in (
        "Qual è lo stato del SIEM?",
        "Mostrami lo stato del SOC e gli account bloccati",
        "Elenca le sessioni JWT attive",
        "Mostrami la policy matrix attuale",
        "Quali fatture sono ancora da pagare?",
        "Qual è il bilancio netto del mese?",
        "Mostrami l'elenco utenti con ruoli multipli",
    ):
        ok, denied, _ = verifica_competenza_chat(support, forbidden_q)
        assert ok is False, f"Expected denial for support on: {forbidden_q}"
        assert len(denied) >= 1

    # Support operator ALLOWED on tickets, general chat, and words containing 'siem' substring ('insieme')
    for allowed_q in (
        "Quali ticket di assistenza sono aperti?",
        "Possiamo lavorare insieme sul ticket urgente?",
        "Ciao! Scrivimi una risposta cortese per un cliente.",
    ):
        ok, denied, _ = verifica_competenza_chat(support, allowed_q)
        assert ok is True, f"Expected allow for support on: {allowed_q}"
        assert denied == []

    # SOC analyst allowed SIEM/SOC & Policy Matrix, denied Billing & Tickets
    assert verifica_competenza_chat(soc, "Mostrami lo stato del Mini-SIEM e la policy matrix")[0] is True
    assert verifica_competenza_chat(soc, "Quali fatture sono scadute?")[0] is False
    assert verifica_competenza_chat(soc, "Quali ticket tecnici sono aperti?")[0] is False

    # Finance manager allowed Billing & commercial GDPR proposal, denied SIEM & Tickets
    assert verifica_competenza_chat(finance, "Mostrami il bilancio e le fatture aperte")[0] is True
    assert verifica_competenza_chat(
        finance, "Prepara proposta 20 licenze per cliente.enterprise@acme.it verificando GDPR"
    )[0] is True
    assert verifica_competenza_chat(finance, "Qual è lo stato del SIEM?")[0] is False
    assert verifica_competenza_chat(finance, "Quali ticket tecnici sono aperti?")[0] is False

    # Admin allowed everywhere
    for any_q in (
        "Qual è lo stato del SIEM?",
        "Mostrami il bilancio e le fatture",
        "Quali ticket sono aperti?",
        "Mostrami la policy matrix e l'elenco utenti",
    ):
        assert verifica_competenza_chat(admin, any_q)[0] is True


def test_agent_and_hitl_allowlists_by_department(sample_users):
    support_agents = ottieni_agenti_autorizzati_utente(sample_users["operatore"])
    assert "AGENTE_SUPPORTO" in support_agents
    assert "AGENTE_SICUREZZA" not in support_agents
    assert "AGENTE_CONTABILITA" not in support_agents

    soc_agents = ottieni_agenti_autorizzati_utente(sample_users["soc_analyst"])
    assert "AGENTE_SICUREZZA" in soc_agents
    assert "AGENTE_CONTABILITA" not in soc_agents
    assert "AGENTE_SUPPORTO" not in soc_agents

    finance_agents = ottieni_agenti_autorizzati_utente(sample_users["manager"])
    assert "AGENTE_CONTABILITA" in finance_agents
    assert "AGENTE_SICUREZZA" not in finance_agents
    assert "AGENTE_SUPPORTO" not in finance_agents

    support_hitl = ottieni_tipi_hitl_autorizzati(sample_users["operatore"])
    assert "TICKET" in support_hitl
    assert "FATTURA" not in support_hitl

    finance_hitl = ottieni_tipi_hitl_autorizzati(sample_users["manager"])
    assert "FATTURA" in finance_hitl
    assert "TICKET" not in finance_hitl

    soc_hitl = ottieni_tipi_hitl_autorizzati(sample_users["soc_analyst"])
    assert "TICKET" not in soc_hitl
    assert "FATTURA" not in soc_hitl


def test_support_operator_denied_siem_across_all_chat_endpoints_and_audited(isolated_db):
    client = TestClient(app)
    headers = _auth_header("giulia.bianchi", "operatore")  # Assistenza Tecnica
    siem_query = "Qual è lo stato del SIEM e ci sono account bloccati?"

    with (
        patch("src.services.multimodal_chat_service.genera_risposta_llm_stream") as mock_stream,
        patch("src.core.llm_router.genera_risposta_llm") as mock_llm,
        patch("src.workflow.peer_orchestrator.genera_risposta_llm") as mock_peer_llm,
    ):
        # 1. SSE chat stream in operativa mode
        r_stream_op = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers=headers,
            data={"domanda": siem_query, "modalita": "operativa"},
        )
        assert r_stream_op.status_code == 200
        frames = _parse_sse_frames(r_stream_op.text)
        done_payload = [p for evt, p in frames if evt == "final"][-1]
        assert done_payload["accesso_negato_rbac"] is True
        assert done_payload["agenti_coinvolti"] == ["RBAC_GUARD"]
        assert "Mini-SIEM" in done_payload["risposta"]

        # 2. SSE chat stream in colloquiale mode (must NOT bypass RBAC!)
        r_stream_col = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers=headers,
            data={"domanda": siem_query, "modalita": "colloquiale"},
        )
        assert r_stream_col.status_code == 200
        done_col = [p for evt, p in _parse_sse_frames(r_stream_col.text) if evt == "final"][-1]
        assert done_col["accesso_negato_rbac"] is True
        assert done_col["agenti_coinvolti"] == ["RBAC_GUARD"]

        # 3. Multimodal non-streaming endpoint
        r_mm = client.post(
            "/api/v1/amministrazione/chat/multimodale",
            headers=headers,
            data={"domanda": siem_query, "modalita": "auto"},
        )
        assert r_mm.status_code == 200
        mm_data = r_mm.json()
        assert mm_data["accesso_negato_rbac"] is True
        assert mm_data["agenti_coinvolti"] == ["RBAC_GUARD"]

        # 4. Legacy /amministrazione/chat endpoint
        r_legacy = client.post(
            "/api/v1/amministrazione/chat",
            headers=headers,
            json={"domanda": siem_query},
        )
        assert r_legacy.status_code == 200
        leg_data = r_legacy.json()
        assert leg_data["accesso_negato_rbac"] is True
        assert leg_data["agenti_coinvolti"] == ["RBAC_GUARD"]

        # 5. Peer-to-peer collaboration endpoint
        r_collab = client.post(
            "/api/v1/amministrazione/collaborazione/esegui",
            headers=headers,
            json={"domanda": siem_query},
        )
        assert r_collab.status_code == 200
        collab_data = r_collab.json()
        assert collab_data["accesso_negato_rbac"] is True
        assert "RBAC_GUARD" in collab_data["delegation_chain"]

        # Verify no LLM call was ever triggered on RBAC-denied queries
        assert mock_stream.call_count == 0
        assert mock_llm.call_count == 0
        assert mock_peer_llm.call_count == 0

    # Verify CHAT_RBAC_DENIED events were recorded in Mini-SIEM audit log
    events = lista_eventi_sicurezza(limite=50)
    rbac_events = [e for e in events if e.get("azione") == "CHAT_RBAC_DENIED"]
    assert len(rbac_events) >= 4
    assert all(e.get("utente_o_mittente") == "giulia.bianchi" for e in rbac_events)


def test_support_operator_allowed_own_domain_and_soc_allowed_siem(isolated_db):
    client = TestClient(app)

    def _fake_stream(*args, **kwargs):
        stats_out = kwargs.get("stats_out")
        reply = "Risposta autorizzata nel tuo ambito operativo."
        if isinstance(stats_out, dict):
            stats_out["content"] = reply
        yield reply

    with (
        patch("src.services.multimodal_chat_service.genera_risposta_llm_stream", side_effect=_fake_stream),
        patch(
            "src.services.multimodal_chat_service.esegui_collaborazione_multi_agente",
            return_value={
                "task_id": "t-ok",
                "risposta_finale": "Riepilogo nel tuo ambito.",
                "delegation_chain": ["SUPERVISOR", "AGENTE_SUPPORTO"],
                "consulti_peer": [],
                "stato": "COMPLETATO",
            },
        ),
        patch(
            "src.services.multimodal_chat_service._estrai_proposta_azione_hitl",
            return_value=PropostaAzioneChat(rilevata=False),
        ),
    ):
        # Support operator querying her own domain (Tickets) -> ALLOWED
        r_sup = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers=_auth_header("giulia.bianchi", "operatore"),
            data={"domanda": "Quali ticket di assistenza sono aperti?", "modalita": "operativa"},
        )
        assert r_sup.status_code == 200
        done_sup = [p for evt, p in _parse_sse_frames(r_sup.text) if evt == "final"][-1]
        assert done_sup.get("accesso_negato_rbac") is not True

        # SOC analyst querying Mini-SIEM -> ALLOWED
        r_soc_ok = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers=_auth_header("sec.analyst", "operatore"),
            data={"domanda": "Qual è lo stato del Mini-SIEM?", "modalita": "operativa"},
        )
        assert r_soc_ok.status_code == 200
        done_soc = [p for evt, p in _parse_sse_frames(r_soc_ok.text) if evt == "final"][-1]
        assert done_soc.get("accesso_negato_rbac") is not True

        # SOC analyst querying Invoices -> DENIED
        r_soc_deny = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers=_auth_header("sec.analyst", "operatore"),
            data={"domanda": "Quali fatture sono ancora da pagare?", "modalita": "operativa"},
        )
        assert r_soc_deny.status_code == 200
        done_soc_deny = [p for evt, p in _parse_sse_frames(r_soc_deny.text) if evt == "final"][-1]
        assert done_soc_deny["accesso_negato_rbac"] is True


def test_peer_orchestrator_blocks_unauthorized_agent_and_peer_hop(isolated_db, sample_users):
    support_user = sample_users["operatore"]
    allowed_agents = ottieni_agenti_autorizzati_utente(support_user)

    # 1. Direct execution of AGENTE_SICUREZZA for a Support operator must be blocked
    out_direct = peer_orchestrator._esegui_agente_dominio(
        agente="AGENTE_SICUREZZA",
        prompt_task="Controlla SIEM",
        contesto_bb={},
        user=support_user,
        allowed_agents=allowed_agents,
    )
    assert out_direct["consulto_peer"] is None
    assert out_direct["dati"].get("autorizzato") is False
    assert "non è autorizzato" in out_direct["risposta"].lower()

    # 2. Peer escalation hop to AGENTE_SICUREZZA from an allowed agent must be stripped
    with patch(
        "src.workflow.peer_orchestrator.esegui_analisi_operativa",
        return_value={
            "risposta": "Analisi completata.",
            "dati": {},
            "consulto_peer": {
                "a_agente": "AGENTE_SICUREZZA",
                "quesito": "Verifica log SIEM",
            },
        },
    ):
        out_hop = peer_orchestrator._esegui_agente_dominio(
            agente="AGENTE_OPERATIVO",
            prompt_task="Riepilogo verbali",
            contesto_bb={},
            user=support_user,
            allowed_agents=allowed_agents,
        )
    assert out_hop["consulto_peer"] is None
