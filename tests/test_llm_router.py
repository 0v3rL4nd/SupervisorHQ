from __future__ import annotations

from unittest.mock import patch

import pytest

from src.core.database import inizializza_database, lista_eventi_sicurezza
from src.core.llm_router import genera_risposta_llm, ottieni_stato_router_llm


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_llm_router.db"
    monkeypatch.setenv("SUPERVISOR_DB_PATH", str(db_file))
    import src.core.db.connection as conn_mod

    monkeypatch.setattr(conn_mod, "DB_PATH", str(db_file))
    inizializza_database()
    return db_file


def test_routing_per_complessita_e_telemetria(isolated_db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_LOW", "ollama")
    monkeypatch.setenv("LLM_MODEL_LOW", "qwen2.5:7b")
    monkeypatch.setenv("LLM_PROVIDER_HIGH", "ollama")
    monkeypatch.setenv("LLM_MODEL_HIGH", "qwen2.5:14b")

    chiamate = []

    def fake_ollama_chat(**kwargs):
        chiamate.append(kwargs["model"])
        return {
            "message": {"content": '{"ok": true}'},
            "prompt_eval_count": 42,
            "eval_count": 18,
        }

    with patch("src.core.llm_router.ollama.chat", side_effect=fake_ollama_chat):
        res_low = genera_risposta_llm(
            prompt="Classifica richiesta",
            complexity="low",
            json_mode=True,
            caller="test_planner",
            username="admin",
        )
        res_high = genera_risposta_llm(
            prompt="Sintetizza report finale",
            complexity="high",
            caller="test_synthesizer",
            username="admin",
        )

    assert chiamate == ["qwen2.5:7b", "qwen2.5:14b"]
    assert res_low.model == "qwen2.5:7b"
    assert res_low.prompt_tokens == 42
    assert res_high.model == "qwen2.5:14b"

    eventi = lista_eventi_sicurezza(limite=10)
    router_events = [e for e in eventi if e["modulo"] == "LLM_ROUTER"]
    assert len(router_events) >= 2
    assert "Tokens=42+18" in router_events[0]["dettaglio"]


def test_fallback_automatico_se_provider_cloud_non_disponibile(isolated_db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_HIGH", "gemini")
    monkeypatch.setenv("LLM_MODEL_HIGH", "gemini-2.5-pro")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:14b")

    with patch(
        "src.core.llm_router.ollama.chat",
        return_value={"message": {"content": "Risposta locale di fallback"}},
    ):
        res = genera_risposta_llm(
            prompt="Analisi complessa",
            complexity="high",
            caller="test_fallback",
            username="admin",
        )

    assert res.fallback_used is True
    assert res.provider == "ollama"
    assert res.model == "qwen2.5:14b"
    assert res.content == "Risposta locale di fallback"

    stato = ottieni_stato_router_llm()
    assert stato["tiers"]["high"]["provider"] == "gemini"
    assert stato["gemini_configured"] is False