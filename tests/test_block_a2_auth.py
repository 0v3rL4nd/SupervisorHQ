from __future__ import annotations

import sqlite3
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import deps as deps_mod
from src.api.routers import auth as auth_router_mod
from src.core import auth as auth_mod
from src.core import database as db_mod
from src.core import security_guard as sg_mod


@pytest.fixture
def auth_client(monkeypatch, tmp_path):
    db_file = tmp_path / "test_supervisorhq.db"
    monkeypatch.setenv("SUPERVISOR_DB_PATH", str(db_file))
    monkeypatch.setattr(db_mod, "DB_PATH", str(db_file))

    conn = sqlite3.connect(str(db_file), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE dipendenti (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            nome_completo TEXT NOT NULL,
            ruolo TEXT NOT NULL DEFAULT 'ROLE_OPERATORE',
            reparto TEXT NOT NULL,
            email_aziendale TEXT,
            google_token_path TEXT,
            google_collegato INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE security_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            modulo TEXT NOT NULL,
            livello_rischio TEXT NOT NULL,
            azione TEXT NOT NULL,
            utente_o_mittente TEXT,
            contesto TEXT,
            dettaglio TEXT
        )
        """
    )
    auth_mod.init_auth_tables(conn)
    conn.execute(
        "INSERT INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto) VALUES (?, ?, ?, ?, ?)",
        ("marco.mgr", db_mod.hash_password("Manager2026!"), "Marco Rossi", "ROLE_MANAGER", "Amministrazione"),
    )
    conn.commit()
    conn.close()

    def _get_test_conn() -> sqlite3.Connection:
        c = sqlite3.connect(str(db_file), check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(db_mod, "get_connection", _get_test_conn)
    monkeypatch.setattr(deps_mod, "get_connection", _get_test_conn)
    monkeypatch.setattr(auth_router_mod, "get_connection", _get_test_conn)
    monkeypatch.setattr(sg_mod, "verifica_rate_limit", lambda *args, **kwargs: (True, 0))
    if hasattr(auth_router_mod, "verifica_rate_limit"):
        monkeypatch.setattr(auth_router_mod, "verifica_rate_limit", lambda *args, **kwargs: (True, 0))

    app = FastAPI()
    app.include_router(auth_router_mod.router)

    with TestClient(app) as client:
        yield client

def test_login_me_and_logout_revocation(auth_client: TestClient):
    r_login = auth_client.post(
        "/api/v1/auth/login",
        json={"username": "marco.mgr", "password": "Manager2026!"},
    )
    assert r_login.status_code == 200
    body = r_login.json()
    assert body["ruolo"] == "manager"
    headers = {"Authorization": f"Bearer {body['access_token']}"}

    assert auth_client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert auth_client.post("/api/v1/auth/logout", headers=headers).status_code == 200
    assert auth_client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_account_lockout_after_five_failures(auth_client: TestClient):
    for _ in range(5):
        r = auth_client.post(
            "/api/v1/auth/login",
            json={"username": "marco.mgr", "password": "WrongPassword!"},
        )
        assert r.status_code == 401

    r_locked = auth_client.post(
        "/api/v1/auth/login",
        json={"username": "marco.mgr", "password": "Manager2026!"},
    )
    assert r_locked.status_code == 423