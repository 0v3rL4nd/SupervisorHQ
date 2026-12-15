from __future__ import annotations

from unittest.mock import patch

from src.core.db import lista_eventi_sicurezza
from src.core.llm_router import (
    DEFAULT_MODEL_HIGH,
    DEFAULT_MODEL_LOW,
    DEFAULT_MODEL_MEDIUM,
    DEFAULT_MODEL_VISION,
    DEFAULT_VISION_FALLBACK,
    genera_risposta_llm,
    ottieni_stato_router_llm,
    stima_difficolta_task,
)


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


def test_dynamic_difficulty_routing_selects_optimal_model_per_task(isolated_db, monkeypatch):
    for var in (
        "LLM_MODEL_LOW",
        "LLM_MODEL_MEDIUM",
        "LLM_MODEL_HIGH",
        "LLM_MODEL_VISION",
        "OLLAMA_MODEL_LOW",
        "OLLAMA_MODEL_MEDIUM",
        "OLLAMA_MODEL_HIGH",
        "OLLAMA_MODEL_VISION",
    ):
        monkeypatch.delenv(var, raising=False)

    models_called: list[str] = []

    def fake_ollama_chat(**kwargs):
        models_called.append(kwargs["model"])
        return {"message": {"content": "ok"}, "prompt_eval_count": 20, "eval_count": 10}

    with patch("src.core.llm_router.ollama.chat", side_effect=fake_ollama_chat):
        # 1. Short colloquial chat -> low (qwen2.5:3b)
        r_low = genera_risposta_llm(
            prompt="Ciao, come puoi aiutarmi oggi?",
            complexity="auto",
            caller="chat_dipendente_colloquiale",
            username="admin",
        )
        # 2. Medium structured task -> medium (qwen2.5:7b)
        r_med = genera_risposta_llm(
            prompt="Analizza questo verbale di riunione e prepara le azioni: " + ("dettaglio operativo " * 110),
            complexity="auto",
            json_mode=True,
            caller="minutes_elabora_verbale",
            username="admin",
        )
        # 3. Heavy / high-reasoning task -> high (qwen2.5:14b)
        r_high = genera_risposta_llm(
            prompt=(
                "Esegui una sintesi esecutiva multi-agente con audit GDPR, analisi SIEM, "
                "verifica policy matrix e confronto bilancio strategico: " + ("contesto " * 500)
            ),
            complexity="auto",
            caller="synthesizer_multi_agente",
            username="admin",
        )
        # 4. Multimodal image task -> vision (qwen2.5vl:7b)
        r_vis = genera_risposta_llm(
            prompt="Leggi questa fattura scansionata",
            complexity="auto",
            images_b64=[("image/png", "iVBORw0KGgo=")],
            caller="portal_chat_multimodale",
            username="admin",
        )

    assert models_called == [
        DEFAULT_MODEL_LOW,
        DEFAULT_MODEL_MEDIUM,
        DEFAULT_MODEL_HIGH,
        DEFAULT_MODEL_VISION,
    ]
    assert r_low.complexity == "low"
    assert r_med.complexity == "medium"
    assert r_high.complexity == "high"
    assert r_vis.complexity == "vision"
    assert r_low.difficulty_score >= 0
    assert r_high.difficulty_score >= 68

    stato = ottieni_stato_router_llm()
    assert stato["dynamic_routing_enabled"] is True
    assert set(stato["tiers"].keys()) == {"low", "medium", "high", "vision"}
    assert stato["tiers"]["low"]["model"] == DEFAULT_MODEL_LOW
    assert stato["tiers"]["medium"]["model"] == DEFAULT_MODEL_MEDIUM
    assert stato["tiers"]["high"]["model"] == DEFAULT_MODEL_HIGH
    assert stato["tiers"]["vision"]["model"] == DEFAULT_MODEL_VISION


def test_vision_and_missing_tier_models_fallback_gracefully(isolated_db, monkeypatch):
    monkeypatch.delenv("LLM_MODEL_VISION", raising=False)
    monkeypatch.delenv("LLM_MODEL_LOW", raising=False)

    attempted: list[str] = []

    def fake_ollama_chat(**kwargs):
        m = kwargs["model"]
        attempted.append(m)
        if m in {DEFAULT_MODEL_VISION, DEFAULT_MODEL_LOW}:
            raise RuntimeError(f"model '{m}' not found")
        return {"message": {"content": f"handled by {m}"}, "prompt_eval_count": 10, "eval_count": 5}

    with patch("src.core.llm_router.ollama.chat", side_effect=fake_ollama_chat):
        # Vision falls back to gemma3:latest first
        r_vis = genera_risposta_llm(
            prompt="Analizza screenshot",
            complexity="auto",
            images_b64=[("image/png", "iVBORw0KGgo=")],
            caller="chat_dipendente_multimodale",
            username="admin",
        )
        # Missing low model falls back to default 14b
        r_low = genera_risposta_llm(
            prompt="Ciao!",
            complexity="auto",
            caller="chat_dipendente_colloquiale",
            username="admin",
        )

    assert r_vis.fallback_used is True
    assert r_vis.model == DEFAULT_VISION_FALLBACK
    assert r_low.fallback_used is True
    assert r_low.model == DEFAULT_MODEL_HIGH
    assert attempted == [
        DEFAULT_MODEL_VISION,
        DEFAULT_VISION_FALLBACK,
        DEFAULT_MODEL_LOW,
        DEFAULT_MODEL_HIGH,
    ]
    tier, score, reason = stima_difficolta_task([{"role": "user", "content": "Ciao"}], caller="chat_dipendente_colloquiale")
    assert tier == "low"
    assert score < 32
    assert "short" in reason