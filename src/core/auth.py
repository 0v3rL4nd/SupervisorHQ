from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal, Optional

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel

SECRET_KEY = os.getenv("SUPERVISORHQ_JWT_SECRET", "CHANGE_ME_IN_ENV_32_CHARS_MIN_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class CurrentUser(BaseModel):
    username: str
    ruolo: Literal["admin", "manager", "operatore"]
    reparto: str
    jti: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    ruolo: Literal["admin", "manager", "operatore"]
    reparto: str
    jti: str


def normalizza_ruolo(ruolo_db: Optional[str]) -> Literal["admin", "manager", "operatore"]:
    r = (ruolo_db or "").strip().upper()
    if r in {"ADMIN", "ROLE_ADMIN"}:
        return "admin"
    if r in {"MANAGER", "ROLE_MANAGER"}:
        return "manager"
    return "operatore"


def init_auth_tables(conn: sqlite3.Connection) -> None:
    """Crea la blacklist JWT (revoked_tokens) e le colonne di lockout su 'dipendenti'."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            jti TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            revoked_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(dipendenti)").fetchall()
    }
    if existing_cols:
        if "failed_attempts" not in existing_cols:
            conn.execute("ALTER TABLE dipendenti ADD COLUMN failed_attempts INTEGER NOT NULL DEFAULT 0")
        if "locked_until" not in existing_cols:
            conn.execute("ALTER TABLE dipendenti ADD COLUMN locked_until TEXT")
    conn.commit()


def authenticate_dipendente_with_lockout(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    verify_password_fn: Callable[[str, str], bool],
) -> TokenResponse:
    """Verifica credenziali, gestisce account lockout (423) ed emette JWT univoco con jti."""
    now = datetime.now(timezone.utc)
    clean_user = (username or "").strip()

    row = conn.execute(
        """
        SELECT username, password_hash, ruolo, reparto, failed_attempts, locked_until
        FROM dipendenti WHERE username = ?
        """,
        (clean_user,),
    ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali non valide.",
        )

    db_user = row["username"]
    pwd_hash = row["password_hash"]
    ruolo_norm = normalizza_ruolo(row["ruolo"])
    reparto = row["reparto"] or "Generale"
    failed_attempts = row["failed_attempts"] or 0
    locked_until = row["locked_until"]

    if locked_until:
        lock_dt = datetime.fromisoformat(locked_until)
        if lock_dt.tzinfo is None:
            lock_dt = lock_dt.replace(tzinfo=timezone.utc)
        if lock_dt > now:
            remaining = int((lock_dt - now).total_seconds() // 60) + 1
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"Account temporaneamente bloccato. Riprova tra {remaining} minuti.",
            )

    if not verify_password_fn(password, pwd_hash):
        attempts = failed_attempts + 1
        new_lock = None
        if attempts >= MAX_FAILED_ATTEMPTS:
            new_lock = (now + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            attempts = 0
        conn.execute(
            "UPDATE dipendenti SET failed_attempts = ?, locked_until = ? WHERE username = ?",
            (attempts, new_lock, db_user),
        )
        conn.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali non valide.",
        )

    conn.execute(
        "UPDATE dipendenti SET failed_attempts = 0, locked_until = NULL WHERE username = ?",
        (db_user,),
    )
    conn.commit()

    jti = str(uuid.uuid4())
    exp = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": db_user,
        "ruolo": ruolo_norm,
        "reparto": reparto,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    return TokenResponse(
        access_token=token,
        expires_in=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        username=db_user,
        ruolo=ruolo_norm,
        reparto=reparto,
        jti=jti,
    )


def revoke_token(conn: sqlite3.Connection, user: CurrentUser, exp_timestamp: int) -> None:
    """Inserisce il jti della sessione corrente nella blacklist SQLite."""
    now_iso = datetime.now(timezone.utc).isoformat()
    exp_iso = datetime.fromtimestamp(exp_timestamp, tz=timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO revoked_tokens (jti, username, revoked_at, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (user.jti, user.username, now_iso, exp_iso),
    )
    conn.commit()


def decode_and_validate_token(token: str, conn: sqlite3.Connection) -> tuple[CurrentUser, int]:
    """Decodifica il JWT, controlla la scadenza e rifiuta i token presenti in revoked_tokens."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessione scaduta.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token non valido.")

    jti = payload.get("jti")
    if not jti:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token privo di jti.")

    revoked = conn.execute("SELECT 1 FROM revoked_tokens WHERE jti = ?", (jti,)).fetchone()
    if revoked:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revocato.")

    user = CurrentUser(
        username=payload["sub"],
        ruolo=normalizza_ruolo(payload.get("ruolo")),
        reparto=payload.get("reparto") or "Generale",
        jti=jti,
    )
    return user, int(payload["exp"])