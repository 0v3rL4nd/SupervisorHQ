"""Shared pytest fixtures for SupervisorHQ test suite."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

import pytest

from src.core import db as db_mod
from src.core import policy_engine as pe_mod
from src.core import security as sg_mod
from src.core.auth import CurrentUser
from src.core.db import connection as db_conn
from src.core.llm_router import LLMResponse


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a fresh, isolated SQLite database for each test and reset runtime caches."""
    db_file = tmp_path / "test_supervisorhq.db"
    monkeypatch.setenv("SUPERVISOR_DB_PATH", str(db_file))
    monkeypatch.setattr(db_conn, "DB_PATH", str(db_file))

    def _open_conn() -> sqlite3.Connection:
        conn = sqlite3.connect(str(db_file), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(db_conn, "get_connection", _open_conn)
    sg_mod.reset_rate_limit()
    pe_mod.invalidate_policy_cache()
    db_mod.inizializza_database()
    try:
        yield db_file
    finally:
        sg_mod.reset_rate_limit()
        pe_mod.invalidate_policy_cache()


@pytest.fixture
def sample_users() -> dict[str, CurrentUser]:
    """Return a standard set of test CurrentUser instances across roles and departments."""
    return {
        "admin": CurrentUser(username="admin", ruolo="admin", reparto="Direzione", jti="jti-admin"),
        "manager": CurrentUser(username="marco.mgr", ruolo="manager", reparto="Amministrazione", jti="jti-mgr"),
        "operatore": CurrentUser(username="giulia.op", ruolo="operatore", reparto="Assistenza Tecnica", jti="jti-op"),
        "op_comm": CurrentUser(username="luca.comm", ruolo="operatore", reparto="Commerciale", jti="jti-comm"),
        "soc_analyst": CurrentUser(username="sec.analyst", ruolo="operatore", reparto="Sicurezza", jti="jti-soc"),
        "soc_manager": CurrentUser(username="sec.manager", ruolo="manager", reparto="Sicurezza", jti="jti-socm"),
    }


@pytest.fixture
def mock_llm_router(monkeypatch: pytest.MonkeyPatch) -> Callable[[str | Callable[..., str]], list[dict]]:
    """Patch `src.core.llm_router.genera_risposta_llm` and record every call."""
    calls: list[dict] = []

    def _install(responder: str | Callable[..., str]) -> list[dict]:
        def _fake_generate(prompt: str, **kwargs) -> LLMResponse:
            calls.append({"prompt": prompt, **kwargs})
            content = responder(prompt, **kwargs) if callable(responder) else responder
            return LLMResponse(
                content=content,
                provider="ollama",
                model="test-mock-model",
                latency_ms=1,
                prompt_tokens=10,
                completion_tokens=10,
                fallback_used=False,
            )

        import src.core.llm_router as router_mod

        monkeypatch.setattr(router_mod, "genera_risposta_llm", _fake_generate)
        return calls

    return _install
