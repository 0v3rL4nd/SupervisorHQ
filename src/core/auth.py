from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal, Optional

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel, Field

SECRET_KEY = (
    os.getenv("JWT_SECRET_KEY")
    or os.getenv("SUPERVISORHQ_JWT_SECRET")
    or "chiave_super_segreta_supervisorhq_2026"
)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

RuoloCanonico = Literal["admin", "manager", "operatore"]


class RoleAssignment(BaseModel):
    """Singola assegnazione (ruolo, reparto): evita escalation trasversale tra reparti diversi."""
    ruolo: RuoloCanonico
    reparto: str


class CurrentUser(BaseModel):
    """
    Identità autenticata propagata in tutto il backend (router, PolicyEngine, tool protetti).
    """
    username: str
    ruolo: RuoloCanonico
    reparto: str
    jti: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)

    def tutte_le_assegnazioni(self) -> list[RoleAssignment]:
        if self.assegnazioni:
            return self.assegnazioni
        return [RoleAssignment(ruolo=self.ruolo, reparto=self.reparto)]

    @property
    def ruoli(self) -> set[str]:
        return {a.ruolo for a in self.tutte_le_assegnazioni()}

    @property
    def reparti(self) -> set[str]:
        return {a.reparto for a in self.tutte_le_assegnazioni()}

    @property
    def is_admin(self) -> bool:
        return "admin" in self.ruoli

    def ha_reparto(self, reparto: str, ruoli_ammessi: set[str] | None = None) -> bool:
        if self.is_admin:
            return True
        target = reparto.strip().lower()
        for a in self.tutte_le_assegnazioni():
            if a.reparto.strip().lower() == target:
                if ruoli_ammessi is None or a.ruolo in ruoli_ammessi:
                    return True
        return False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    ruolo: RuoloCanonico
    reparto: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)
    jti: str


def normalizza_ruolo(ruolo_db: Optional[str]) -> RuoloCanonico:
    r = (ruolo_db or "").strip().upper()
    if r in {"ADMIN", "ROLE_ADMIN"}:
        return "admin"
    if r in {"MANAGER", "ROLE_MANAGER"}:
        return "manager"
    return "operatore"


def _carica_assegnazioni_utente(
    conn: sqlite3.Connection,
    username: str,
    ruolo_primario: RuoloCanonico,
    reparto_primario: str,
) -> list[RoleAssignment]:
    try:
        rows = conn.execute(
            "SELECT ruolo, reparto FROM dipendenti_ruoli WHERE username = ? ORDER BY id ASC",
            (username,),
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []

    if rows:
        return [
            RoleAssignment(
                ruolo=normalizza_ruolo(r["ruolo"]),
                reparto=(r["reparto"] or "Generale").strip(),
            )
            for r in rows
        ]
    return [RoleAssignment(ruolo=ruolo_primario, reparto=reparto_primario)]


def init_auth_tables(conn: sqlite3.Connection) -> None:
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
    reparto = (row["reparto"] or "Generale").strip()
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

    assegnazioni = _carica_assegnazioni_utente(conn, db_user, ruolo_norm, reparto)
    jti = str(uuid.uuid4())
    exp = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": db_user,
        "ruolo": ruolo_norm,
        "reparto": reparto,
        "assegnazioni": [a.model_dump() for a in assegnazioni],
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
        assegnazioni=assegnazioni,
        jti=jti,
    )


def revoke_token(conn: sqlite3.Connection, user: CurrentUser, exp_timestamp: int) -> None:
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

    ruolo_primario = normalizza_ruolo(payload.get("ruolo"))
    reparto_primario = (payload.get("reparto") or "Generale").strip()

    raw_ass = payload.get("assegnazioni") or []
    assegnazioni = [
        RoleAssignment(
            ruolo=normalizza_ruolo(item.get("ruolo")),
            reparto=(item.get("reparto") or "Generale").strip(),
        )
        for item in raw_ass
        if isinstance(item, dict)
    ]

    user = CurrentUser(
        username=payload["sub"],
        ruolo=ruolo_primario,
        reparto=reparto_primario,
        jti=jti,
        assegnazioni=assegnazioni,
    )
    return user, int(payload["exp"])