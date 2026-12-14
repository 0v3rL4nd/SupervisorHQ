from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator, Literal, Optional

import ollama

from src.core.db import registra_evento_sicurezza

TaskComplexity = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class LLMRouteConfig:
    complexity: TaskComplexity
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
    complexity: TaskComplexity
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback_used: bool = False


def _default_model() -> str:
    return os.getenv("OLLAMA_MODEL", "qwen2.5:14b").strip() or "qwen2.5:14b"


def risolvi_configurazione_rotta(complexity: TaskComplexity = "medium") -> LLMRouteConfig:
    """
    Risolve provider, modello e parametri in base alla complessità del task
    leggendo le variabili d'ambiente con fallback sicuro su Ollama locale.
    """
    base_model = _default_model()
    tier = complexity.lower().strip()

    if tier == "low":
        provider = os.getenv("LLM_PROVIDER_LOW", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        model = os.getenv("LLM_MODEL_LOW", os.getenv("OLLAMA_MODEL_LOW", base_model)).strip() or base_model
        return LLMRouteConfig(
            complexity="low",
            provider=provider,
            model=model,
            temperature=float(os.getenv("LLM_TEMP_LOW", "0.1")),
            num_ctx=int(os.getenv("LLM_CTX_LOW", "4096")),
            timeout_sec=float(os.getenv("LLM_TIMEOUT_LOW", "30")),
        )

    if tier == "high":
        provider = os.getenv("LLM_PROVIDER_HIGH", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        model = os.getenv("LLM_MODEL_HIGH", os.getenv("OLLAMA_MODEL_HIGH", base_model)).strip() or base_model
        return LLMRouteConfig(
            complexity="high",
            provider=provider,
            model=model,
            temperature=float(os.getenv("LLM_TEMP_HIGH", "0.25")),
            num_ctx=int(os.getenv("LLM_CTX_HIGH", "8192")),
            timeout_sec=float(os.getenv("LLM_TIMEOUT_HIGH", "90")),
        )

    provider = os.getenv("LLM_PROVIDER_MEDIUM", os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
    model = os.getenv("LLM_MODEL_MEDIUM", os.getenv("OLLAMA_MODEL_MEDIUM", base_model)).strip() or base_model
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


def genera_risposta_llm(
    *,
    prompt: Optional[str] = None,
    messages: Optional[list[dict[str, str]]] = None,
    system_prompt: Optional[str] = None,
    complexity: TaskComplexity = "medium",
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    caller: str = "system",
    username: str = "sistema",
    log_telemetry: bool = True,
) -> LLMResponse:
    """
    Factory/Router centrale per tutte le chiamate LLM:
    - Instrada automaticamente su provider/modello configurato per `complexity` ('low', 'medium', 'high').
    - Supporta input multimodale Vision (`images_b64`) su Ollama, Gemini e OpenAI-compatible.
    - Se il provider primario fallisce (es. API key assente o rete down), esegue fallback su Ollama locale.
    - Registra modello, latenza (ms) e token nel Mini-SIEM per benchmarking e audit.
    """
    msg_list = _prepare_messages(prompt, messages, system_prompt)
    cfg = risolvi_configurazione_rotta(complexity)
    t0 = time.perf_counter()
    fallback_used = False
    used_provider = cfg.provider
    used_model = cfg.model

    try:
        text, p_tok, c_tok = _esegui_su_provider(cfg, msg_list, json_mode=json_mode, images_b64=images_b64)
    except Exception as primary_err:
        fallback_model = _default_model()
        if cfg.provider == "ollama" and cfg.model == fallback_model:
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_CALL_ERROR",
                    dettaglio=f"Caller={caller} | Tier={complexity} | Modello={cfg.model} | Errore: {primary_err}",
                    utente_o_mittente=username,
                    contesto=caller,
                )
            raise

        fallback_cfg = LLMRouteConfig(
            complexity=cfg.complexity,
            provider="ollama",
            model=fallback_model,
            temperature=cfg.temperature,
            num_ctx=cfg.num_ctx,
            timeout_sec=cfg.timeout_sec,
        )
        fallback_used = True
        used_provider = "ollama"
        used_model = fallback_model

        if log_telemetry:
            registra_evento_sicurezza(
                modulo="LLM_ROUTER",
                livello_rischio="MEDIO",
                azione="LLM_FALLBACK",
                dettaglio=(
                    f"Caller={caller} | Fallback da {cfg.provider}:{cfg.model} a ollama:{fallback_model} "
                    f"per errore: {primary_err}"
                ),
                utente_o_mittente=username,
                contesto=caller,
            )

        text, p_tok, c_tok = _call_ollama(fallback_cfg, msg_list, json_mode=json_mode, images_b64=images_b64)

    latency_ms = int((time.perf_counter() - t0) * 1000)

    if log_telemetry:
        registra_evento_sicurezza(
            modulo="LLM_ROUTER",
            livello_rischio="BASSO",
            azione="LLM_CALL_COMPLETED",
            dettaglio=(
                f"Caller={caller} | Tier={complexity} | Provider={used_provider}:{used_model} "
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
    )


def genera_risposta_llm_stream(
    *,
    prompt: Optional[str] = None,
    messages: Optional[list[dict[str, str]]] = None,
    system_prompt: Optional[str] = None,
    complexity: TaskComplexity = "medium",
    json_mode: bool = False,
    images_b64: Optional[list[tuple[str, str]]] = None,
    caller: str = "system_stream",
    username: str = "sistema",
    log_telemetry: bool = True,
    stats_out: Optional[dict[str, Any]] = None,
) -> Iterator[str]:
    """
    Streaming version of `genera_risposta_llm` yielding incremental text deltas with
    automatic Ollama local fallback and Mini-SIEM telemetry upon completion.
    """
    msg_list = _prepare_messages(prompt, messages, system_prompt)
    cfg = risolvi_configurazione_rotta(complexity)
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
        fallback_model = _default_model()
        if collected or (cfg.provider == "ollama" and cfg.model == fallback_model):
            if log_telemetry:
                registra_evento_sicurezza(
                    modulo="LLM_ROUTER",
                    livello_rischio="MEDIO",
                    azione="LLM_CALL_ERROR",
                    dettaglio=f"Caller={caller} | Tier={complexity} | Modello={cfg.model} | Errore: {primary_err}",
                    utente_o_mittente=username,
                    contesto=caller,
                )
            raise

        fallback_cfg = LLMRouteConfig(
            complexity=cfg.complexity,
            provider="ollama",
            model=fallback_model,
            temperature=cfg.temperature,
            num_ctx=cfg.num_ctx,
            timeout_sec=cfg.timeout_sec,
        )
        fallback_used = True
        used_provider = "ollama"
        used_model = fallback_model

        if log_telemetry:
            registra_evento_sicurezza(
                modulo="LLM_ROUTER",
                livello_rischio="MEDIO",
                azione="LLM_FALLBACK",
                dettaglio=(
                    f"Caller={caller} | Fallback stream da {cfg.provider}:{cfg.model} a ollama:{fallback_model} "
                    f"per errore: {primary_err}"
                ),
                utente_o_mittente=username,
                contesto=caller,
            )

        for delta in _stream_ollama(fallback_cfg, msg_list, json_mode=json_mode, images_b64=images_b64, usage_out=usage):
            collected.append(delta)
            yield delta

    latency_ms = int((time.perf_counter() - t0) * 1000)
    full_text = "".join(collected).strip()

    if stats_out is not None:
        stats_out.update(
            {
                "content": full_text,
                "provider": used_provider,
                "model": used_model,
                "complexity": cfg.complexity,
                "latency_ms": latency_ms,
                "prompt_tokens": usage["prompt_tokens"],
                "completion_tokens": usage["completion_tokens"],
                "fallback_used": fallback_used,
            }
        )

    if log_telemetry:
        registra_evento_sicurezza(
            modulo="LLM_ROUTER",
            livello_rischio="BASSO",
            azione="LLM_CALL_COMPLETED",
            dettaglio=(
                f"Caller={caller} | Tier={complexity} | Provider={used_provider}:{used_model} "
                f"| Latency={latency_ms}ms | Tokens={usage['prompt_tokens']}+{usage['completion_tokens']} "
                f"| Fallback={fallback_used} | Stream=True"
            ),
            utente_o_mittente=username,
            contesto=caller,
        )


def ottieni_stato_router_llm() -> dict[str, Any]:
    """Restituisce la configurazione attiva delle tre fasce di complessità per diagnostica/API."""
    tiers = {}
    for tier in ("low", "medium", "high"):
        c = risolvi_configurazione_rotta(tier)  # type: ignore[arg-type]
        tiers[tier] = {
            "provider": c.provider,
            "model": c.model,
            "temperature": c.temperature,
            "num_ctx": c.num_ctx,
            "timeout_sec": c.timeout_sec,
        }
    return {
        "default_local_model": _default_model(),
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