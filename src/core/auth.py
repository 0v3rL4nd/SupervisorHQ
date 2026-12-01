from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal, Optional

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel, Field

# ==============================================================================
# CONFIGURAZIONE SICUREZZA JWT & ACCOUNT LOCKOUT
# ==============================================================================
# Chiave di firma HS256: in produzione va sempre iniettata via variabile d'ambiente.
SECRET_KEY = os.getenv("SUPERVISORHQ_JWT_SECRET", "CHANGE_ME_IN_ENV_32_CHARS_MIN_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))

# Protezione anti brute-force: dopo 5 tentativi falliti l'account viene bloccato per 15 minuti (HTTP 423).
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

RuoloCanonico = Literal["admin", "manager", "operatore"]


# ==============================================================================
# MODELLI IDENTITÀ (MULTI-RUOLO PER REPARTO)
# ==============================================================================
class RoleAssignment(BaseModel):
    """Singola assegnazione (ruolo, reparto): evita escalation trasversale tra reparti diversi."""
    ruolo: RuoloCanonico
    reparto: str


class CurrentUser(BaseModel):
    """
    Identità autenticata propagata in tutto il backend (router, PolicyEngine, tool protetti).
    Mantiene `ruolo` e `reparto` come profilo primario per retrocompatibilità e aggiunge
    `assegnazioni` per supportare utenti con più ruoli/reparti contemporaneamente.
    """
    username: str
    ruolo: RuoloCanonico
    reparto: str
    jti: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)

    def tutte_le_assegnazioni(self) -> list[RoleAssignment]:
        """Restituisce tutte le assegnazioni attive, con fallback automatico al profilo primario."""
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
        """
        Verifica se l'utente appartiene al reparto indicato (opzionalmente con uno specifico ruolo).
        Gli amministratori hanno visibilità globale su tutti i reparti.
        """
        if self.is_admin:
            return True
        target = reparto.strip().lower()
        for a in self.tutte_le_assegnazioni():
            if a.reparto.strip().lower() == target:
                if ruoli_ammessi is None or a.ruolo in ruoli_ammessi:
                    return True
        return False


class TokenResponse(BaseModel):
    """Payload restituito al client dopo login riuscito."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    ruolo: RuoloCanonico
    reparto: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)
    jti: str


# ==============================================================================
# HELPER NORMALIZZAZIONE E LETTURA ASSEGNAZIONI
# ==============================================================================
def normalizza_ruolo(ruolo_db: Optional[str]) -> RuoloCanonico:
    """Converte varianti DB legacy ('ROLE_ADMIN', 'ADMIN', 'Manager') nei 3 ruoli canonici."""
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
    """Legge le coppie (ruolo, reparto) da `dipendenti_ruoli`; se assenti, usa il profilo primario."""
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


# ==============================================================================
# INIZIALIZZAZIONE TABELLE AUTH (BLACKLIST JWT & LOCKOUT)
# ==============================================================================
def init_auth_tables(conn: sqlite3.Connection) -> None:
    """Crea la blacklist JWT (`revoked_tokens`) e aggiunge le colonne di lockout su `dipendenti`."""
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


# ==============================================================================
# AUTENTICAZIONE, REVOCA E VALIDAZIONE TOKEN
# ==============================================================================
def authenticate_dipendente_with_lockout(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    verify_password_fn: Callable[[str, str], bool],
) -> TokenResponse:
    """
    Flusso completo di autenticazione:
    1. Controlla esistenza utente e stato di eventuale lockout (HTTP 423).
    2. Verifica la password; in caso di errore incrementa `failed_attempts` e applica il blocco.
    3. Azzera i tentativi falliti, carica le assegnazioni multi-ruolo ed emette JWT con `jti` univoco.
    """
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

    # Verifica se l'account è attualmente in lockout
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

    # Verifica password con gestione progressiva del lockout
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

    # Login riuscito: resetta il contatore di lockout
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
    """Registra il `jti` della sessione nella blacklist SQLite (usato al logout o revoca SOC)."""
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
    """
    Decodifica il JWT, verifica firma e scadenza, controlla la blacklist `revoked_tokens`
    e ricostruisce `CurrentUser` completo di tutte le assegnazioni (ruolo, reparto).
    """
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