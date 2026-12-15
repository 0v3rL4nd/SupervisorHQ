"""Customer Portal 6-digit OTP verification and HMAC-signed HttpOnly session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from typing import Any, Optional

from src.core.config import (
    PORTAL_OTP_TTL_SECONDS,
    PORTAL_SESSION_TTL_SECONDS,
    TZ_ROME,
    get_token_encryption_key,
)
from src.core.db import connection as db_conn
from src.core.db.security_repo import registra_evento_sicurezza

logger = logging.getLogger(__name__)

MAX_OTP_ATTEMPTS = 5


def _ensure_otp_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS portal_otp_codes (
            email TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            expires_at REAL NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )


def _portal_signing_key() -> bytes:
    return hashlib.sha256(f"portal-otp-session:{get_token_encryption_key()}".encode("utf-8")).digest()


def _hash_otp_code(email: str, code: str, salt: str) -> str:
    msg = f"{email.strip().lower()}:{code.strip()}:{salt}".encode("utf-8")
    return hmac.new(_portal_signing_key(), msg, hashlib.sha256).hexdigest()


def is_portal_otp_dev_echo_enabled() -> bool:
    """Return True when local dev mode allows echoing OTP fallback if email delivery is unavailable."""
    raw = os.getenv("PORTAL_OTP_DEV_ECHO", "1").strip().lower()
    return raw in {"1", "true", "yes"}


def _try_send_otp_email(email: str, code: str, ttl_minutes: int) -> bool:
    """Attempt to deliver the OTP via the configured Gmail integration; returns True on success."""
    if os.getenv("PORTAL_OTP_SEND_EMAIL", "1").strip().lower() not in {"1", "true", "yes"}:
        return False
    try:
        from src.tools.email_tools import invia_email

        esito = invia_email(
            destinatario=email,
            oggetto="SupervisorHQ — Codice di verifica Portale Clienti",
            corpo=(
                f"Il tuo codice di verifica (OTP) per accedere al Portale Clienti SupervisorHQ è:\n\n"
                f"    {code}\n\n"
                f"Il codice è valido per {ttl_minutes} minuti. Se non hai richiesto questo accesso, ignora questa email."
            ),
            username="admin",
        )
        return bool(esito) and "ERRORE" not in str(esito).upper()
    except Exception as exc:
        logger.info("[PORTAL OTP] Email delivery unavailable for %s (%s); using fallback.", email, exc)
        return False


def genera_otp_portale(email: str, ip_address: str = "unknown") -> dict[str, Any]:
    """Generate and persist a 6-digit salted OTP for a customer email."""
    email_norm = (email or "").strip().lower()
    if not email_norm or "@" not in email_norm:
        raise ValueError("Indirizzo email non valido.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    code_hash = _hash_otp_code(email_norm, code, salt)
    expires_at = time.time() + PORTAL_OTP_TTL_SECONDS
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")

    with db_conn.get_connection() as conn:
        _ensure_otp_table(conn)
        conn.execute(
            """
            INSERT INTO portal_otp_codes (email, code_hash, salt, attempts, max_attempts, expires_at, created_at)
            VALUES (?, ?, ?, 0, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                code_hash = excluded.code_hash,
                salt = excluded.salt,
                attempts = 0,
                max_attempts = excluded.max_attempts,
                expires_at = excluded.expires_at,
                created_at = excluded.created_at
            """,
            (email_norm, code_hash, salt, MAX_OTP_ATTEMPTS, expires_at, now_str),
        )
        conn.commit()

    ttl_min = max(1, PORTAL_OTP_TTL_SECONDS // 60)
    sent_via_email = _try_send_otp_email(email_norm, code, ttl_min)

    registra_evento_sicurezza(
        modulo="PORTAL_OTP",
        livello_rischio="BASSO",
        azione="OTP_ISSUED",
        dettaglio=f"OTP generato per {email_norm} (email_sent={sent_via_email}).",
        utente_o_mittente=email_norm,
        contesto=f"ip={ip_address}",
    )

    out: dict[str, Any] = {
        "email": email_norm,
        "expires_in_sec": PORTAL_OTP_TTL_SECONDS,
        "sent_via_email": sent_via_email,
    }
    if not sent_via_email and is_portal_otp_dev_echo_enabled():
        out["dev_otp"] = code
    return out


def verifica_otp_portale(email: str, code: str, ip_address: str = "unknown") -> str:
    """
    Verify a 6-digit OTP for `email` with constant-time comparison and attempt limit.
    Returns an HMAC-signed portal session token on success, or raises ValueError.
    """
    email_norm = (email or "").strip().lower()
    code_clean = re.sub(r"[\s-]+", "", code or "")
    if not email_norm or not code_clean:
        raise ValueError("Inserisci email e codice OTP a 6 cifre.")

    with db_conn.get_connection() as conn:
        _ensure_otp_table(conn)
        row = conn.execute(
            "SELECT code_hash, salt, attempts, max_attempts, expires_at FROM portal_otp_codes WHERE email = ?",
            (email_norm,),
        ).fetchone()

        if not row:
            raise ValueError("Nessun codice OTP attivo per questa email. Richiedi un nuovo codice.")

        now = time.time()
        if float(row["expires_at"]) < now:
            conn.execute("DELETE FROM portal_otp_codes WHERE email = ?", (email_norm,))
            conn.commit()
            raise ValueError("Codice OTP scaduto. Richiedi un nuovo codice.")

        attempts = int(row["attempts"])
        max_attempts = int(row["max_attempts"])
        if attempts >= max_attempts:
            conn.execute("DELETE FROM portal_otp_codes WHERE email = ?", (email_norm,))
            conn.commit()
            registra_evento_sicurezza(
                modulo="PORTAL_OTP",
                livello_rischio="ALTO",
                azione="OTP_MAX_ATTEMPTS",
                dettaglio=f"Superati {max_attempts} tentativi OTP falliti per {email_norm}.",
                utente_o_mittente=email_norm,
                contesto=f"ip={ip_address}",
            )
            raise ValueError("Troppi tentativi errati. Richiedi un nuovo codice OTP.")

        expected_hash = str(row["code_hash"])
        computed_hash = _hash_otp_code(email_norm, code_clean, str(row["salt"]))
        if not hmac.compare_digest(computed_hash, expected_hash):
            new_attempts = attempts + 1
            conn.execute(
                "UPDATE portal_otp_codes SET attempts = ? WHERE email = ?",
                (new_attempts, email_norm),
            )
            conn.commit()
            registra_evento_sicurezza(
                modulo="PORTAL_OTP",
                livello_rischio="MEDIO",
                azione="OTP_INVALID",
                dettaglio=f"Codice OTP errato per {email_norm} (tentativo {new_attempts}/{max_attempts}).",
                utente_o_mittente=email_norm,
                contesto=f"ip={ip_address}",
            )
            raise ValueError(f"Codice OTP non valido ({max_attempts - new_attempts} tentativi rimasti).")

        # Consume OTP immediately (single-use)
        conn.execute("DELETE FROM portal_otp_codes WHERE email = ?", (email_norm,))
        conn.commit()

    registra_evento_sicurezza(
        modulo="PORTAL_OTP",
        livello_rischio="BASSO",
        azione="OTP_VERIFIED",
        dettaglio=f"Sessione portale verificata via OTP per {email_norm}.",
        utente_o_mittente=email_norm,
        contesto=f"ip={ip_address}",
    )
    return crea_token_sessione_portale(email_norm)


def crea_token_sessione_portale(email: str) -> str:
    """Create an HMAC-SHA256 signed, expiring session token bound to a verified customer email."""
    email_norm = (email or "").strip().lower()
    exp = int(time.time()) + PORTAL_SESSION_TTL_SECONDS
    raw_payload = f"{email_norm}|{exp}|{secrets.token_urlsafe(10)}".encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw_payload).decode("ascii")
    sig = hmac.new(_portal_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verifica_token_sessione_portale(token: Optional[str]) -> Optional[str]:
    """Verify an HMAC-signed portal session token and return the verified email, or None if invalid/expired."""
    raw = (token or "").strip()
    if "." not in raw:
        return None
    payload_b64, received_sig = raw.rsplit(".", 1)
    expected_sig = hmac.new(_portal_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received_sig, expected_sig):
        return None
    try:
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        email, exp_str, _nonce = decoded.split("|", 2)
        if int(exp_str) < int(time.time()):
            return None
        return email.strip().lower() or None
    except Exception:
        return None
