"""Tests for AI chat streaming (SSE), colloquial mode, Vision image guard, hybrid FTS5+RRF RAG citations, and chat HITL dual-approval."""

from __future__ import annotations

import json
import sqlite3
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.core import llm_router, rbac_rag as rag_mod
from src.core.db import salva_verbale_con_azioni
from src.core.security import crea_token, validate_chat_attachment_magic_bytes
from src.services import multimodal_chat_service as chat_svc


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


def test_chat_mode_classifier_colloquial_vs_operational():
    assert chat_svc.classifica_modalita_chat("Ciao! Come va oggi?", "auto", False) == "colloquiale"
    assert chat_svc.classifica_modalita_chat("Spiegami cos'è il TDD con un esempio", "auto", False) == "colloquiale"
    assert chat_svc.classifica_modalita_chat("Quali ticket sono ancora aperti?", "auto", False) == "operativa"
    assert chat_svc.classifica_modalita_chat("Ciao", "auto", ha_allegato=True) == "operativa"
    assert chat_svc.classifica_modalita_chat("Quali fatture mancano?", "colloquiale", False) == "colloquiale"
    assert chat_svc.classifica_modalita_chat("Ciao!", "operativa", False) == "operativa"


def test_llm_router_streaming_and_vision_payloads(isolated_db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_LOW", "ollama")
    monkeypatch.setenv("LLM_MODEL_LOW", "qwen2.5:7b")

    captured: list[dict] = []

    def fake_ollama_stream(**kwargs):
        captured.append(kwargs)
        yield {"message": {"content": "Ciao "}}
        yield {"message": {"content": "mondo!"}, "prompt_eval_count": 12, "eval_count": 4}

    stats: dict = {}
    with patch("src.core.llm_router.ollama.chat", side_effect=fake_ollama_stream):
        deltas = list(
            llm_router.genera_risposta_llm_stream(
                prompt="Saluta",
                complexity="low",
                images_b64=[("image/png", "iVBORw0KGgo=")],
                caller="test_stream",
                username="admin",
                stats_out=stats,
            )
        )

    assert deltas == ["Ciao ", "mondo!"]
    assert stats["content"] == "Ciao mondo!"
    assert stats["prompt_tokens"] == 12
    assert stats["completion_tokens"] == 4
    assert captured[0]["stream"] is True
    assert captured[0]["messages"][-1]["images"] == ["iVBORw0KGgo="]


def test_chat_attachment_image_magic_bytes_guard(isolated_db):
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    jpg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 16
    webp_bytes = b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 8
    fake_exe_as_png = b"MZ\x90\x00not_a_png"

    assert validate_chat_attachment_magic_bytes(png_bytes, "screen.png")[0::2] == (True, "image")
    assert validate_chat_attachment_magic_bytes(jpg_bytes, "photo.jpg")[0::2] == (True, "image")
    assert validate_chat_attachment_magic_bytes(webp_bytes, "shot.webp")[0::2] == (True, "image")
    assert validate_chat_attachment_magic_bytes(fake_exe_as_png, "evil.png")[0] is False


def test_hybrid_fts5_rrf_rag_respects_rbac_and_returns_citations(isolated_db, sample_users):
    safe_check = lambda txt, ctx="": {"sicuro": True}

    rag_mod.indicizza_documento_rbac(
        nome_file="guida_pos.md",
        titolo="Guida POS",
        testo="Procedura di riavvio terminale POS e verifica connessione VPN aziendale.",
        user=sample_users["admin"],
        classification="INTERNO",
        allowed_roles=["admin", "manager", "operatore"],
        allowed_departments=["Assistenza Tecnica"],
        embed_fn=lambda _: [1.0, 0.0],
        security_check_fn=safe_check,
    )
    rag_mod.indicizza_documento_rbac(
        nome_file="stipendi_dir.md",
        titolo="Stipendi Direzione",
        testo="Bonus dirigenti e politica retributiva VPN riservata alla Direzione.",
        user=sample_users["admin"],
        classification="CONFIDENZIALE",
        allowed_roles=["admin"],
        allowed_departments=["Direzione"],
        embed_fn=lambda _: [1.0, 0.0],
        security_check_fn=safe_check,
    )

    chunks_op = rag_mod.recupera_contesto_rbac(
        query="terminale POS VPN",
        user=sample_users["operatore"],
        embed_fn=lambda _: [1.0, 0.0],
    )
    assert len(chunks_op) == 1
    assert chunks_op[0].nome_file == "guida_pos.md"

    citations = rag_mod.estrai_citazioni_rag(chunks_op)
    assert len(citations) == 1
    assert citations[0]["nome_file"] == "guida_pos.md"
    assert citations[0]["chunk_index"] == 0
    assert "POS" in citations[0]["estratto"]


def test_sse_stream_endpoints_colloquial_and_operational_with_image(isolated_db, monkeypatch):
    def fake_stream(*args, **kwargs):
        stats_out = kwargs.get("stats_out")
        imgs = kwargs.get("images_b64")
        text = "Ho analizzato lo screenshot PNG!" if imgs else "Ciao! Tutto bene, come posso aiutarti?"
        if stats_out is not None:
            stats_out.update({"content": text, "latency_ms": 12, "provider": "ollama", "model": "mock"})
        for part in [text[:10], text[10:]]:
            yield part

    monkeypatch.setattr(chat_svc, "genera_risposta_llm_stream", fake_stream)
    monkeypatch.setattr(chat_svc, "enforce_semantic_firewall", lambda *a, **kw: None)

    with TestClient(app) as client:
        # 1. Public portal colloquial stream
        r_pub = client.post(
            "/api/v1/portale/chat/stream",
            data={"email": "cliente@example.com", "domanda": "Ciao, come stai?", "modalita": "colloquiale"},
        )
        assert r_pub.status_code == 200
        assert "text/event-stream" in r_pub.headers["content-type"]
        frames = _parse_sse_frames(r_pub.text)
        events = [e for e, _ in frames]
        assert "status" in events
        assert "token" in events
        assert events[-1] == "final"
        final_pub = dict(frames)["final"]
        assert final_pub["modalita"] == "colloquiale"
        assert "Ciao!" in final_pub["risposta"]

        # 2. Authenticated employee stream with PNG image attachment (Vision)
        token = crea_token("admin", "admin", ip_address="127.0.0.1")
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
        r_emp = client.post(
            "/api/v1/amministrazione/chat/stream",
            headers={"Authorization": f"Bearer {token}"},
            data={"domanda": "Cosa mostra questo screenshot?", "modalita": "colloquiale"},
            files={"file": ("errore.png", png_bytes, "image/png")},
        )
        assert r_emp.status_code == 200
        emp_frames = _parse_sse_frames(r_emp.text)
        final_emp = dict(emp_frames)["final"]
        assert final_emp["allegato_letto"] == "errore.png"
        assert final_emp["allegato_tipo"] == "image"
        assert "screenshot PNG" in final_emp["risposta"]


def test_chat_hitl_confirmation_enforces_dual_approval_for_high_risk(isolated_db):
    salva_verbale_con_azioni(
        username="admin",
        titolo="Proposta AI da Chat",
        fonte="CHAT",
        testo_originale="Emetti fattura da 2500 euro",
        riepilogo="Emissione fattura ad alto importo",
        azioni=[
            {
                "tipo": "FATTURA",
                "assegnatario_username": "admin",
                "agente_competente": "AGENTE_CONTABILITA",
                "descrizione": "Emetti fattura € 2500",
                "payload": {"azione": "EMETTI", "importo": 2500.0, "direzione": "USCITA"},
            }
        ],
    )
    with sqlite3.connect(str(isolated_db)) as conn:
        azione_id = conn.execute("SELECT id FROM verbali_azioni ORDER BY id DESC LIMIT 1").fetchone()[0]

    token = crea_token("admin", "admin", ip_address="127.0.0.1")
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # Missing dual confirmation must be rejected with HTTP 400
        r_no_dual = client.post(
            f"/api/v1/amministrazione/chat/azioni/{azione_id}/conferma",
            headers=headers,
            json={},
        )
        assert r_no_dual.status_code == 400

        # Explicit dual confirmation with reason succeeds
        r_ok = client.post(
            f"/api/v1/amministrazione/chat/azioni/{azione_id}/conferma",
            headers=headers,
            json={"conferma_critica": True, "motivo_conferma": "Autorizzato da Direzione"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["dati"]["stato"] == "ESEGUITA"
