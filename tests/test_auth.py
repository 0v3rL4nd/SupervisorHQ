"""Unit tests for authentication, JWT revocation, and brute-force account lockout."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routers import auth as auth_router_mod
from src.core import security as sg_mod


@pytest.fixture
def auth_client(isolated_db, monkeypatch):
    with sqlite3.connect(str(isolated_db)) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto) "
            "VALUES (?, ?, ?, ?, ?)",
            ("marco.mgr", sg_mod.hash_password("Manager2026!"), "Marco Rossi", "ROLE_MANAGER", "Amministrazione"),
        )
        conn.commit()

    monkeypatch.setattr(sg_mod, "verifica_rate_limit", lambda *args, **kwargs: (True, 0))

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
