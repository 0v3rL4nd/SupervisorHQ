from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator, Literal, Optional

import ollama

from src.core.db import registra_evento_sicurezza

ResolvedTier = Literal["low", "medium", "high", "vision"]
TaskComplexity = Literal["auto", "low", "medium", "high", "vision"]

# Default local Ollama models chosen per task difficulty tier
DEFAULT_MODEL_LOW = "qwen2.5:3b"
DEFAULT_MODEL_MEDIUM = "qwen2.5:7b"
DEFAULT_MODEL_HIGH = "qwen2.5:14b"
DEFAULT_MODEL_VISION = "qwen2.5vl:7b"
DEFAULT_VISION_FALLBACK = "gemma3:latest"

_HIGH_COMPLEXITY_CALLERS = frozenset({
    "synthesizer_multi_agente",
    "agente_sicurezza",
    "agente_compliance",
})

_LIGHTWEIGHT_CALLERS = frozenset({
    "chat_dipendente_colloquiale",
    "portal_chat_colloquiale",
    "inbox_bozza_triage",
    "minutes_arricchisci_email",
    "minutes_revisione_documento",
    "chat_hitl_extractor",
    "portal_doc_action_extractor",
    "supervisor_router",
    "supervisor_peer_planner",
})

_HIGH_REASONING_RE = re.compile(
    r"\b(?:"
    r"audit|gdpr|siem|compliance|policy\s+matrix|violazion\w*|"
    r"bilancio|cash\s*flow|strategi\w*|contratt\w*|legal\w*|"
    r"architettur\w*|confronta|diagnosi|piano\s+d['’]?azione|"
    r"multi-?agente|blackboard|sintesi\s+esecutiva|rischio\s+alto|"
    r"root\s+cause|incident\s+response"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LLMRouteConfig:
    complexity: ResolvedTier
    provider: str
    model: str
    temperature: float
    num_ctx: int
    timeout_sec: float


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    complexity: ResolvedTier
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback_used: bool = False
    difficulty_score: int = -1
    routing_reason: str = "explicit"


def _default_model() -> str:
    return os.getenv("OLLAMA_MODEL", DEFAULT_MODEL_HIGH).strip() or DEFAULT_MODEL_HIGH


def _default_vision_fallback() -> str:
    return os.getenv("OLLAMA_VISION_FALLBACK", DEFAULT_VISION_FALLBACK).strip() or DEFAULT_VISION_FALLBACK


def stima_difficolta_task(
    messages: list[dict[str, str]],
    *,
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    caller: str = "system",
    requested_complexity: TaskComplexity = "auto",
) -> tuple[ResolvedTier, int, str]:
    """
    Dynamically estimate the optimal model tier (`low`, `medium`, `high`, `vision`)
    for any task based on multimodal attachments, prompt volume, structured JSON output,
    conversation depth, reasoning keywords, and caller profile.

    Explicit tiers (`low`, `medium`, `high`, `vision`) are honored deterministically;
    `auto` dynamically selects the best model for the task's real difficulty.
    """
    req = (requested_complexity or "auto").strip().lower()
    if req in {"low", "medium", "high", "vision"}:
        return req, -1, "explicit"  # type: ignore[return-value]

    if images_b64:
        return "vision", 80, "multimodal_image"

    caller_norm = (caller or "").strip().lower()
    full_text = "\n".join(str(m.get("content") or "") for m in messages)
    total_chars = len(full_text)
    user_text = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "user")

    score = 0
    reasons: list[str] = []

    if total_chars < 1400:
        score += 10
        reasons.append(f"short({total_chars}c)")
    elif total_chars < 3800:
        score += 30
        reasons.append(f"medium({total_chars}c)")
    elif total_chars < 7500:
        score += 50
        reasons.append(f"long({total_chars}c)")
    else:
        score += 70
        reasons.append(f"very_long({total_chars}c)")

    if json_mode:
        score += 15
        reasons.append("json")

    if len(messages) >= 6:
        score += 10
        reasons.append("multi_turn")

    reasoning_hits = _HIGH_REASONING_RE.findall(user_text or full_text)
    if reasoning_hits:
        bonus = 30 if len(reasoning_hits) >= 2 else 22
        score += bonus
        reasons.append(f"reasoning({len(reasoning_hits)})")

    if caller_norm in _HIGH_COMPLEXITY_CALLERS:
        score += 25
        reasons.append(f"caller_high({caller_norm})")
    elif caller_norm in _LIGHTWEIGHT_CALLERS:
        score -= 15
        reasons.append(f"caller_fast({caller_norm})")

    score = max(0, min(100, score))
    if score < 32:
        tier: ResolvedTier = "low"
    elif score < 68:
        tier = "medium"
    else:
        tier = "high"

    return tier, score, ",".join(reasons) or "auto"


def risolvi_configurazione_rotta(complexity: TaskComplexity = "medium") -> LLMRouteConfig:
    """
    Risolve provider, modello e parametri in base alla complessità del task
    leggendo le variabili d'ambiente con default locali bilanciati per fascia:
    - low    -> qwen2.5:3b   (veloce: chat colloquiale, triage, estrazioni brevi)
    - medium -> qwen2.5:7b   (bilanciato: verbali standard, agenti, ticket, portale)
    - high   -> qwen2.5:14b  (profondo: sintesi multi-agente, SOC/GDPR, verbali lunghi)
    - vision -> qwen2.5vl:7b (multimodale: screenshot, foto documenti/fatture)
    """
    tier = (complexity or "medium").lower().strip()
    if tier == "auto":
        tier = "medium"

    if tier == "low":
        provider = os.getenv("LLM_PROVIDER_LOW", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        model = (
            os.getenv("LLM_MODEL_LOW")
            or os.getenv("OLLAMA_MODEL_LOW")
            or DEFAULT_MODEL_LOW
        ).strip()
        return LLMRouteConfig(
            complexity="low",
            provider=provider,
            model=model,
            temperature=float(os.getenv("LLM_TEMP_LOW", "0.1")),
            num_ctx=int(os.getenv("LLM_CTX_LOW", "4096")),
            timeout_sec=float(os.getenv("LLM_TIMEOUT_LOW", "30")),
        )

    if tier == "vision":
        provider = os.getenv("LLM_PROVIDER_VISION", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        model = (
            os.getenv("LLM_MODEL_VISION")
            or os.getenv("OLLAMA_MODEL_VISION")
            or DEFAULT_MODEL_VISION
        ).strip()
        return LLMRouteConfig(
            complexity="vision",
            provider=provider,
            model=model,
            temperature=float(os.getenv("LLM_TEMP_VISION", "0.15")),
            num_ctx=int(os.getenv("LLM_CTX_VISION", "8192")),
            timeout_sec=float(os.getenv("LLM_TIMEOUT_VISION", "90")),
        )

    if tier == "high":
        provider = os.getenv("LLM_PROVIDER_HIGH", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        model = (
            os.getenv("LLM_MODEL_HIGH")
            or os.getenv("OLLAMA_MODEL_HIGH")
            or _default_model()
        ).strip()
        return LLMRouteConfig(
            complexity="high",
            provider=provider,
            model=model,
            temperature=float(os.getenv("LLM_TEMP_HIGH", "0.25")),
            num_ctx=int(os.getenv("LLM_CTX_HIGH", "8192")),
            timeout_sec=float(os.getenv("LLM_TIMEOUT_HIGH", "120")),
        )

    provider = os.getenv("LLM_PROVIDER_MEDIUM", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
    model = (
        os.getenv("LLM_MODEL_MEDIUM")
        or os.getenv("OLLAMA_MODEL_MEDIUM")
        or DEFAULT_MODEL_MEDIUM
    ).strip()
    return LLMRouteConfig(
        complexity="medium",
        provider=provider,
        model=model,
        temperature=float(os.getenv("LLM_TEMP_MEDIUM", "0.15")),
        num_ctx=int(os.getenv("LLM_CTX_MEDIUM", "8192")),
        timeout_sec=float(os.getenv("LLM_TIMEOUT_MEDIUM", "60")),
    )


def _attach_images_ollama(
    messages: list[dict[str, Any]],
    images_b64: Optional[list[tuple[str, str]]],
) -> list[dict[str, Any]]:
    if not images_b64:
        return messages
    cloned = [dict(m) for m in messages]
    raw_list = [b64 for _, b64 in images_b64 if b64]
    if not raw_list:
        return cloned
    for msg in reversed(cloned):
        if msg.get("role") == "user":
            msg["images"] = raw_list
            return cloned
    cloned.append({"role": "user", "content": "", "images": raw_list})
    return cloned


def _call_ollama(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
) -> tuple[str, int, int]:
    kwargs: dict[str, Any] = {
        "model": cfg.model,
        "messages": _attach_images_ollama(messages, images_b64),
        "options": {
            "temperature": cfg.temperature,
            "num_ctx": cfg.num_ctx,
        },
    }
    if json_mode:
        kwargs["format"] = "json"

    resp = ollama.chat(**kwargs)
    content = str(resp["message"]["content"]).strip()
    prompt_tok = int(resp.get("prompt_eval_count") or 0)
    comp_tok = int(resp.get("eval_count") or 0)
    return content, prompt_tok, comp_tok


def _stream_ollama(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    usage_out: Optional[dict[str, int]] = None,
) -> Iterator[str]:
    kwargs: dict[str, Any] = {
        "model": cfg.model,
        "messages": _attach_images_ollama(messages, images_b64),
        "stream": True,
        "options": {
            "temperature": cfg.temperature,
            "num_ctx": cfg.num_ctx,
        },
    }
    if json_mode:
        kwargs["format"] = "json"

    stream = ollama.chat(**kwargs)
    for chunk in stream:
        msg = chunk.get("message") if isinstance(chunk, dict) else getattr(chunk, "message", None)
        delta = ""
        if isinstance(msg, dict):
            delta = str(msg.get("content") or "")
        elif msg is not None:
            delta = str(getattr(msg, "content", "") or "")
        if delta:
            yield delta
        if usage_out is not None and isinstance(chunk, dict):
            if chunk.get("prompt_eval_count"):
                usage_out["prompt_tokens"] = int(chunk["prompt_eval_count"])
            if chunk.get("eval_count"):
                usage_out["completion_tokens"] = int(chunk["eval_count"])


def _build_gemini_payload(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
) -> dict[str, Any]:
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role", "user")
        txt = m.get("content", "")
        if role == "system":
            system_parts.append(txt)
        else:
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": txt}]})

    if images_b64:
        img_parts = [
            {"inlineData": {"mimeType": mime or "image/png", "data": b64}}
            for mime, b64 in images_b64
            if b64
        ]
        if img_parts:
            target = next((c for c in reversed(contents) if c["role"] == "user"), None)
            if target is not None:
                target["parts"].extend(img_parts)
            else:
                contents.append({"role": "user", "parts": img_parts})

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": cfg.temperature,
        },
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    return payload


def _call_gemini_rest(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
) -> tuple[str, int, int]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY non configurata.")

    payload = _build_gemini_payload(cfg, messages, json_mode=json_mode, images_b64=images_b64)
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{cfg.model}:generateContent?key={api_key}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    text = "".join(p.get("text", "") for p in parts).strip()
    usage = data.get("usageMetadata") or {}
    return (
        text,
        int(usage.get("promptTokenCount") or 0),
        int(usage.get("candidatesTokenCount") or 0),
    )


def _stream_gemini_rest(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    usage_out: Optional[dict[str, int]] = None,
) -> Iterator[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY non configurata.")

    payload = _build_gemini_payload(cfg, messages, json_mode=json_mode, images_b64=images_b64)
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{cfg.model}:streamGenerateContent?alt=sse&key={api_key}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout_sec) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if not body or body == "[DONE]":
                continue
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                continue
            candidates = data.get("candidates") or []
            parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
            delta = "".join(p.get("text", "") for p in parts)
            if delta:
                yield delta
            usage = data.get("usageMetadata")
            if usage_out is not None and isinstance(usage, dict):
                if usage.get("promptTokenCount"):
                    usage_out["prompt_tokens"] = int(usage["promptTokenCount"])
                if usage.get("candidatesTokenCount"):
                    usage_out["completion_tokens"] = int(usage["candidatesTokenCount"])


def _build_openai_messages(
    messages: list[dict[str, str]],
    images_b64: Optional[list[tuple[str, str]]],
) -> list[dict[str, Any]]:
    if not images_b64:
        return [dict(m) for m in messages]
    cloned: list[dict[str, Any]] = [dict(m) for m in messages]
    img_blocks = [
        {"type": "image_url", "image_url": {"url": f"data:{mime or 'image/png'};base64,{b64}"}}
        for mime, b64 in images_b64
        if b64
    ]
    if not img_blocks:
        return cloned
    for msg in reversed(cloned):
        if msg.get("role") == "user":
            msg["content"] = [{"type": "text", "text": str(msg.get("content") or "")}, *img_blocks]
            return cloned
    cloned.append({"role": "user", "content": img_blocks})
    return cloned


def _call_openai_compatible(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
) -> tuple[str, int, int]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key and "api.openai.com" in base_url:
        raise RuntimeError("OPENAI_API_KEY non configurata.")

    payload: dict[str, Any] = {
        "model": cfg.model,
        "messages": _build_openai_messages(messages, images_b64),
        "temperature": cfg.temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    choices = data.get("choices") or []
    text = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    usage = data.get("usage") or {}
    return (
        text,
        int(usage.get("prompt_tokens") or 0),
        int(usage.get("completion_tokens") or 0),
    )


def _stream_openai_compatible(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    usage_out: Optional[dict[str, int]] = None,
) -> Iterator[str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key and "api.openai.com" in base_url:
        raise RuntimeError("OPENAI_API_KEY non configurata.")

    payload: dict[str, Any] = {
        "model": cfg.model,
        "messages": _build_openai_messages(messages, images_b64),
        "temperature": cfg.temperature,
        "stream": True,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout_sec) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if not body or body == "[DONE]":
                continue
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                continue
            choices = data.get("choices") or []
            if choices:
                delta = str((choices[0].get("delta") or {}).get("content") or "")
                if delta:
                    yield delta
            usage = data.get("usage")
            if usage_out is not None and isinstance(usage, dict):
                if usage.get("prompt_tokens"):
                    usage_out["prompt_tokens"] = int(usage["prompt_tokens"])
                if usage.get("completion_tokens"):
                    usage_out["completion_tokens"] = int(usage["completion_tokens"])


def _esegui_su_provider(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool,
    images_b64: Optional[list[tuple[str, str]]] = None,
) -> tuple[str, int, int]:
    if cfg.provider == "gemini":
        return _call_gemini_rest(cfg, messages, json_mode=json_mode, images_b64=images_b64)
    if cfg.provider in {"openai", "openai_compatible"}:
        return _call_openai_compatible(cfg, messages, json_mode=json_mode, images_b64=images_b64)
    return _call_ollama(cfg, messages, json_mode=json_mode, images_b64=images_b64)


def _stream_su_provider(
    cfg: LLMRouteConfig,
    messages: list[dict[str, str]],
    json_mode: bool,
    images_b64: Optional[list[tuple[str, str]]] = None,
    usage_out: Optional[dict[str, int]] = None,
) -> Iterator[str]:
    if cfg.provider == "gemini":
        return _stream_gemini_rest(cfg, messages, json_mode=json_mode, images_b64=images_b64, usage_out=usage_out)
    if cfg.provider in {"openai", "openai_compatible"}:
        return _stream_openai_compatible(cfg, messages, json_mode=json_mode, images_b64=images_b64, usage_out=usage_out)
    return _stream_ollama(cfg, messages, json_mode=json_mode, images_b64=images_b64, usage_out=usage_out)


def _prepare_messages(
    prompt: Optional[str],
    messages: Optional[list[dict[str, str]]],
    system_prompt: Optional[str],
) -> list[dict[str, str]]:
    msg_list: list[dict[str, str]] = []
    if messages:
        msg_list = list(messages)
    else:
        if system_prompt:
            msg_list.append({"role": "system", "content": system_prompt})
        if prompt is not None:
            msg_list.append({"role": "user", "content": prompt})
    if not msg_list:
        raise ValueError("Fornire `prompt` oppure `messages` a genera_risposta_llm.")
    return msg_list


def _fallback_models_for_route(cfg: LLMRouteConfig) -> list[str]:
    """Return ordered local Ollama fallback models when the primary model is unavailable or not yet pulled."""
    candidates: list[str] = []
    if cfg.complexity == "vision":
        candidates.append(_default_vision_fallback())
    candidates.append(_default_model())
    out: list[str] = []
    for m in candidates:
        if m and m not in out and not (cfg.provider == "ollama" and cfg.model == m):
            out.append(m)
    return out


def genera_risposta_llm(
    *,
    prompt: Optional[str] = None,
    messages: Optional[list[dict[str, str]]] = None,
    system_prompt: Optional[str] = None,
    complexity: TaskComplexity = "auto",
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    caller: str = "system",
    username: str = "sistema",
    log_telemetry: bool = True,
) -> LLMResponse:
    """
    Factory/Router centrale per tutte le chiamate LLM:
    - Quando `complexity='auto'`, stima dinamicamente la difficoltà del task (`low`, `medium`, `high`, `vision`).
    - Supporta input multimodale Vision (`images_b64`) su Ollama, Gemini e OpenAI-compatible.
    - Se il modello/provider primario fallisce (es. non ancora scaricato o API key assente), esegue fallback su Ollama locale.
    - Registra modello, fascia dinamica, latenza (ms) e token nel Mini-SIEM per benchmarking e audit.
    """
    msg_list = _prepare_messages(prompt, messages, system_prompt)
    resolved_tier, diff_score, routing_reason = stima_difficolta_task(
        msg_list,
        json_mode=json_mode,
        images_b64=images_b64,
        caller=caller,
        requested_complexity=complexity,
    )
    cfg = risolvi_configurazione_rotta(resolved_tier)
    t0 = time.perf_counter()
    fallback_used = False
    used_provider = cfg.provider
    used_model = cfg.model

    try:
        text, p_tok, c_tok = _esegui_su_provider(cfg, msg_list, json_mode=json_mode, images_b64=images_b64)
    except Exception as primary_err:
        fallbacks = _fallback_models_for_route(cfg)
        if not fallbacks:
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_CALL_ERROR",
                    dettaglio=f"Caller={caller} | Tier={resolved_tier} | Modello={cfg.model} | Errore: {primary_err}",
                    utente_o_mittente=username,
                    contesto=caller,
                )
            raise

        last_err: Exception = primary_err
        text, p_tok, c_tok = "", 0, 0
        succeeded = False
        for fb_model in fallbacks:
            fallback_cfg = LLMRouteConfig(
                complexity=cfg.complexity,
                provider="ollama",
                model=fb_model,
                temperature=cfg.temperature,
                num_ctx=cfg.num_ctx,
                timeout_sec=cfg.timeout_sec,
            )
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_FALLBACK",
                    dettaglio=(
                        f"Caller={caller} | Fallback da {cfg.provider}:{cfg.model} a ollama:{fb_model} "
                        f"per errore: {last_err}"
                    ),
                    utente_o_mittente=username,
                    contesto=caller,
                )
            try:
                text, p_tok, c_tok = _call_ollama(
                    fallback_cfg, msg_list, json_mode=json_mode, images_b64=images_b64
                )
                fallback_used = True
                used_provider = "ollama"
                used_model = fb_model
                succeeded = True
                break
            except Exception as fb_err:
                last_err = fb_err

        if not succeeded:
            raise last_err

    latency_ms = int((time.perf_counter() - t0) * 1000)

    if log_telemetry:
        score_tag = f" | Score={diff_score}({routing_reason})" if diff_score >= 0 else ""
        registra_evento_sicurezza(
            modulo="LLM_ROUTER",
            livello_rischio="BASSO",
            azione="LLM_CALL_COMPLETED",
            dettaglio=(
                f"Caller={caller} | Tier={resolved_tier}{score_tag} | Provider={used_provider}:{used_model} "
                f"| Latency={latency_ms}ms | Tokens={p_tok}+{c_tok} | Fallback={fallback_used}"
            ),
            utente_o_mittente=username,
            contesto=caller,
        )

    return LLMResponse(
        content=text,
        provider=used_provider,
        model=used_model,
        complexity=cfg.complexity,
        latency_ms=latency_ms,
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        fallback_used=fallback_used,
        difficulty_score=diff_score,
        routing_reason=routing_reason,
    )


def genera_risposta_llm_stream(
    *,
    prompt: Optional[str] = None,
    messages: Optional[list[dict[str, str]]] = None,
    system_prompt: Optional[str] = None,
    complexity: TaskComplexity = "auto",
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    caller: str = "system_stream",
    username: str = "sistema",
    log_telemetry: bool = True,
    stats_out: Optional[dict[str, Any]] = None,
) -> Iterator[str]:
    """
    Streaming version of `genera_risposta_llm` with dynamic difficulty routing,
    automatic Ollama local fallback, and Mini-SIEM telemetry upon completion.
    """
    msg_list = _prepare_messages(prompt, messages, system_prompt)
    resolved_tier, diff_score, routing_reason = stima_difficolta_task(
        msg_list,
        json_mode=json_mode,
        images_b64=images_b64,
        caller=caller,
        requested_complexity=complexity,
    )
    cfg = risolvi_configurazione_rotta(resolved_tier)
    t0 = time.perf_counter()
    fallback_used = False
    used_provider = cfg.provider
    used_model = cfg.model
    usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0}
    collected: list[str] = []

    try:
        for delta in _stream_su_provider(cfg, msg_list, json_mode=json_mode, images_b64=images_b64, usage_out=usage):
            collected.append(delta)
            yield delta
    except Exception as primary_err:
        fallbacks = [] if collected else _fallback_models_for_route(cfg)
        if not fallbacks:
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_CALL_ERROR",
                    dettaglio=f"Caller={caller} | Tier={resolved_tier} | Modello={cfg.model} | Errore: {primary_err}",
                    utente_o_mittente=username,
                    contesto=caller,
                )
            raise

        last_err: Exception = primary_err
        succeeded = False
        for fb_model in fallbacks:
            fallback_cfg = LLMRouteConfig(
                complexity=cfg.complexity,
                provider="ollama",
                model=fb_model,
                temperature=cfg.temperature,
                num_ctx=cfg.num_ctx,
                timeout_sec=cfg.timeout_sec,
            )
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_FALLBACK",
                    dettaglio=(
                        f"Caller={caller} | Fallback stream da {cfg.provider}:{cfg.model} a ollama:{fb_model} "
                        f"per errore: {last_err}"
                    ),
                    utente_o_mittente=username,
                    contesto=caller,
                )
            try:
                for delta in _stream_ollama(
                    fallback_cfg, msg_list, json_mode=json_mode, images_b64=images_b64, usage_out=usage
                ):
                    collected.append(delta)
                    yield delta
                fallback_used = True
                used_provider = "ollama"
                used_model = fb_model
                succeeded = True
                break
            except Exception as fb_err:
                last_err = fb_err
                if collected:
                    raise

        if not succeeded:
            raise last_err

    latency_ms = int((time.perf_counter() - t0) * 1000)
    full_text = "".join(collected).strip()

    if stats_out is not None:
        stats_out.update(
            {
                "content": full_text,
                "provider": used_provider,
                "model": used_model,
                "complexity": cfg.complexity,
                "difficulty_score": diff_score,
                "routing_reason": routing_reason,
                "latency_ms": latency_ms,
                "prompt_tokens": usage["prompt_tokens"],
                "completion_tokens": usage["completion_tokens"],
                "fallback_used": fallback_used,
            }
        )

    if log_telemetry:
        score_tag = f" | Score={diff_score}({routing_reason})" if diff_score >= 0 else ""
        registra_evento_sicurezza(
            modulo="LLM_ROUTER",
            livello_rischio="BASSO",
            azione="LLM_CALL_COMPLETED",
            dettaglio=(
                f"Caller={caller} | Tier={resolved_tier}{score_tag} | Provider={used_provider}:{used_model} "
                f"| Latency={latency_ms}ms | Tokens={usage['prompt_tokens']}+{usage['completion_tokens']} "
                f"| Fallback={fallback_used} | Stream=True"
            ),
            utente_o_mittente=username,
            contesto=caller,
        )


def ottieni_stato_router_llm() -> dict[str, Any]:
    """Restituisce la configurazione attiva delle fasce di difficoltà (low/medium/high/vision) per diagnostica/API."""
    tiers = {}
    for tier in ("low", "medium", "high", "vision"):
        c = risolvi_configurazione_rotta(tier)  # type: ignore[arg-type]
        tiers[tier] = {
            "provider": c.provider,
            "model": c.model,
            "temperature": c.temperature,
            "num_ctx": c.num_ctx,
            "timeout_sec": c.timeout_sec,
        }
    return {
        "dynamic_routing_enabled": True,
        "default_local_model": _default_model(),
        "default_vision_fallback": _default_vision_fallback(),
        "embed_model": os.getenv("LLM_EMBED_MODEL", "nomic-embed-text").strip() or "nomic-embed-text",
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "openai_configured": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "tiers": tiers,
    }

def genera_embedding_llm(text: str, model: Optional[str] = None) -> Optional[list[float]]:
    """
    Genera il vettore di embedding usando il provider configurato (`LLM_EMBED_PROVIDER`)
    con fallback su Ollama (`nomic-embed-text`) e degradazione sicura a None (scoring lessicale).
    """
    pulito = (text or "").strip()
    if not pulito:
        return None

    provider = os.getenv("LLM_EMBED_PROVIDER", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
    embed_model = (model or os.getenv("LLM_EMBED_MODEL", "nomic-embed-text")).strip() or "nomic-embed-text"

    try:
        if provider == "gemini":
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            if api_key:
                g_model = os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004").strip()
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{g_model}:embedContent?key={api_key}"
                payload = {"content": {"parts": [{"text": pulito}]}}
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                vals = (data.get("embedding") or {}).get("values")
                if isinstance(vals, list) and vals:
                    return [float(x) for x in vals]

        if provider in {"openai", "openai_compatible"}:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
            base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
            if api_key or "api.openai.com" not in base_url:
                o_model = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small").strip()
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                req = urllib.request.Request(
                    f"{base_url}/embeddings",
                    data=json.dumps({"model": o_model, "input": pulito}).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                items = data.get("data") or []
                emb = items[0].get("embedding") if items else None
                if isinstance(emb, list) and emb:
                    return [float(x) for x in emb]
    except Exception:
        pass

    # Fallback / default locale su Ollama
    try:
        resp = ollama.embed(model=embed_model, input=pulito)
        embeddings = resp.get("embeddings") if isinstance(resp, dict) else getattr(resp, "embeddings", None)
        if embeddings and isinstance(embeddings[0], list):
            return [float(x) for x in embeddings[0]]
    except Exception:
        return None
    return None