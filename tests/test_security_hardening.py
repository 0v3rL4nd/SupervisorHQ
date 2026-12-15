"""Enterprise security hardening tests: HttpOnly cookies, refresh rotation/reuse detection, SQLite rate limit, Portal OTP, and Idempotency."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from src.api.server import app
from src.core.db import lista_eventi_sicurezza
from src.core.security.rate_limiter import _REQUEST_LOG, verifica_rate_limit
from src.tools.ticket_tools import apri_ticket


def test_httponly_cookie_auth_refresh_rotation_and_reuse_detection(isolated_db):
    with TestClient(app) as client:
        # 1. Login sets HttpOnly access & refresh cookies
        r_login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "Supervisor2026!"},
        )
        assert r_login.status_code == 200
        set_cookie_headers = r_login.headers.get_list("set-cookie")
        assert any("shq_access_token=" in c and "httponly" in c.lower() for c in set_cookie_headers)
        assert any("shq_refresh_token=" in c and "httponly" in c.lower() for c in set_cookie_headers)
        first_refresh = client.cookies.get("shq_refresh_token")
        assert first_refresh

        # 2. /auth/me works via HttpOnly cookie alone (no Authorization header)
        r_me = client.get("/api/v1/auth/me")
        assert r_me.status_code == 200
        assert r_me.json()["username"] == "admin"

        # 3. /auth/refresh rotates refresh token and issues new access JWT
        r_ref = client.post("/api/v1/auth/refresh")
        assert r_ref.status_code == 200
        second_refresh = client.cookies.get("shq_refresh_token")
        assert second_refresh and second_refresh != first_refresh

        # 4. Replaying the OLD rotated refresh token from a separate client triggers family-wide revocation (401 + SIEM CRITICO)
        client.cookies.clear()
        r_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
        assert r_replay.status_code == 401

        # Even the previously valid second refresh token is now revoked!
        r_second_after_compromise = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": second_refresh},
        )
        assert r_second_after_compromise.status_code == 401

        siem_actions = {ev["azione"] for ev in lista_eventi_sicurezza(limite=20)}
        assert "REFRESH_TOKEN_REUSE_DETECTED" in siem_actions


def test_sqlite_rate_limiter_persists_and_resets(isolated_db):
    for _ in range(3):
        ok, retry = verifica_rate_limit("10.1.2.3", "/api/v1/test-persist", max_richieste=3, finestra_sec=60)
        assert ok is True
        assert retry == 0

    with sqlite3.connect(str(isolated_db)) as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM rate_limit_hits WHERE ip = '10.1.2.3' AND endpoint = '/api/v1/test-persist'"
        ).fetchone()[0]
    assert cnt == 3

    ok_blocked, retry_blocked = verifica_rate_limit("10.1.2.3", "/api/v1/test-persist", max_richieste=3, finestra_sec=60)
    assert ok_blocked is False
    assert retry_blocked >= 1

    # Legacy `_REQUEST_LOG.clear()` must also clear SQLite table
    _REQUEST_LOG.clear()
    ok_after, _ = verifica_rate_limit("10.1.2.3", "/api/v1/test-persist", max_richieste=3, finestra_sec=60)
    assert ok_after is True


def test_customer_portal_otp_guards_pii_and_prevents_cross_email_access(isolated_db, monkeypatch):
    monkeypatch.setenv("PORTAL_OTP_SEND_EMAIL", "0")
    monkeypatch.setenv("PORTAL_OTP_DEV_ECHO", "1")

    apri_ticket("alice@example.com", "Stampante bloccata", "ALTA")
    apri_ticket("bob@example.com", "Errore VPN riservato", "CRITICA")

    with TestClient(app) as client:
        # 1. Unverified access to tickets and chat history is blocked (401)
        assert client.get("/api/v1/portale/ticket?email=alice@example.com").status_code == 401
        assert client.get("/api/v1/portale/chat/storico?email=alice@example.com").status_code == 401

        # 2. Request OTP for Alice
        r_req = client.post("/api/v1/portale/auth/request-otp", json={"email": "alice@example.com"})
        assert r_req.status_code == 200
        otp = r_req.json().get("dev_otp")
        assert otp and len(otp) == 6

        # 3. Wrong OTP fails
        r_bad = client.post(
            "/api/v1/portale/auth/verify-otp",
            json={"email": "alice@example.com", "code": "000000" if otp != "000000" else "999999"},
        )
        assert r_bad.status_code == 400

        # 4. Valid OTP verifies session & sets HttpOnly cookie
        r_ok = client.post(
            "/api/v1/portale/auth/verify-otp",
            json={"email": "alice@example.com", "code": otp},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["verified"] is True

        # Single-use OTP cannot be replayed
        r_reuse = client.post(
            "/api/v1/portale/auth/verify-otp",
            json={"email": "alice@example.com", "code": otp},
        )
        assert r_reuse.status_code == 400

        # 5. Alice can read ONLY her own tickets, NEVER Bob's (403)
        r_alice = client.get("/api/v1/portale/ticket?email=alice@example.com")
        assert r_alice.status_code == 200
        assert len(r_alice.json()["dati"]) == 1
        assert "Stampante" in r_alice.json()["dati"][0]["problema"]

        r_bob = client.get("/api/v1/portale/ticket?email=bob@example.com")
        assert r_bob.status_code == 403

        # 6. Logout clears portal session cookie
        assert client.post("/api/v1/portale/auth/logout").status_code == 200
        assert client.get("/api/v1/portale/ticket?email=alice@example.com").status_code == 401


def test_hardened_security_headers_and_cookie_idempotency_replay(isolated_db):
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        csp = r_home.headers.get("content-security-policy", "")
        assert "object-src 'none'" in csp
        assert "base-uri 'self'" in csp
        assert "form-action 'self'" in csp
        assert "blob:" in csp
        assert r_home.headers.get("x-permitted-cross-domain-policies") == "none"
        assert r_home.headers.get("cross-origin-opener-policy") == "same-origin"
        assert "no-cache" in (r_home.headers.get("cache-control") or "")

        r_js = client.get("/static/js/client.js")
        assert r_js.status_code == 200
        assert "no-cache" in (r_js.headers.get("cache-control") or "")

        # Login with HttpOnly cookie and send duplicate POST with same Idempotency-Key
        assert client.post(
            "/api/v1/auth/login",
            json={"username": "elena.conti", "password": "Contabilita2026!"},
        ).status_code == 200

        idem_headers = {"Idempotency-Key": "test-idem-key-001"}
        payload = {"importo": 450.0, "direzione": "ATTIVA", "email_cliente": "dup@test.it", "descrizione": "Test"}

        r1 = client.post("/api/v1/amministrazione/fatture/nuova", json=payload, headers=idem_headers)
        assert r1.status_code == 200
        num1 = r1.json()["numero_fattura"]

        r2 = client.post("/api/v1/amministrazione/fatture/nuova", json=payload, headers=idem_headers)
        assert r2.status_code == 200
        assert r2.headers.get("x-idempotent-replay") == "true"
        assert r2.json()["numero_fattura"] == num1
