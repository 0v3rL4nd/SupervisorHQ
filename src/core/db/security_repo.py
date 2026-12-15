from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from src.core.config import LOCKOUT_MINUTES, MAX_FAILED_ATTEMPTS, TZ_ROME
from src.core.db import connection as db_conn


def _assicura_tabelle_soc(conn: sqlite3.Connection) -> None:
    """Garantisce che le tabelle `active_sessions` e `account_lockouts` esistano anche su DB minimali."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS active_sessions (
            jti TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            ip_address TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            revoked_by TEXT,
            revoked_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS account_lockouts (
            username TEXT PRIMARY KEY,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            last_ip TEXT,
            updated_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS refresh_tokens (
            token_hash TEXT PRIMARY KEY,
            family_id TEXT NOT NULL,
            username TEXT NOT NULL,
            ip_address TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            replaced_by_hash TEXT
        )
        """
    )


# ==============================================================================
# MINI-SIEM: SECURITY AUDIT LOG
# ==============================================================================
def registra_evento_sicurezza(
    modulo: str,
    livello_rischio: str,
    azione: str,
    dettaglio: str,
    utente_o_mittente: str = "sistema",
    contesto: str = "",
) -> None:
    """Scrive un evento persistente nella tabella `security_audit_log` (fail-safe in caso di errore I/O)."""
    try:
        ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
        with db_conn.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO security_audit_log
                    (timestamp, modulo, livello_rischio, azione, utente_o_mittente, contesto, dettaglio)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    modulo.upper(),
                    livello_rischio.upper(),
                    azione.upper(),
                    utente_o_mittente,
                    contesto,
                    dettaglio[:500],
                ),
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ [AUDIT LOG] Impossibile scrivere evento su SQLite: {e}")


def lista_eventi_sicurezza(limite: int = 50) -> list[dict]:
    with db_conn.get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, timestamp, modulo, livello_rischio, azione,
                   utente_o_mittente, contesto, dettaglio
            FROM security_audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (limite,),
        ).fetchall()
        return [dict(r) for r in rows]


def statistiche_sicurezza() -> dict:
    with db_conn.get_connection() as conn:
        totale = conn.execute("SELECT COUNT(*) FROM security_audit_log").fetchone()[0]
        alto = conn.execute(
            "SELECT COUNT(*) FROM security_audit_log WHERE livello_rischio IN ('ALTO', 'CRITICO')"
        ).fetchone()[0]
        dlp = conn.execute("SELECT COUNT(*) FROM security_audit_log WHERE modulo = 'OUTPUT_DLP'").fetchone()[0]
        return {"totale_eventi": totale, "rischio_alto": alto, "violazioni_dlp": dlp}


# ==============================================================================
# POLICY MATRIX DINAMICA SU SQLITE
# ==============================================================================
_POLICY_RULES_VERSION = 0


def get_policy_rules_version() -> int:
    """Return a monotonically increasing counter bumped on every policy_rules write."""
    return _POLICY_RULES_VERSION


def lista_policy_rules_db() -> list[dict[str, Any]]:
    """Restituisce tutte le regole salvate nella tabella `policy_rules`."""
    try:
        with db_conn.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT tool_name, allowed_roles_json, allowed_agents_json,
                       allowed_departments_json, base_autonomy, max_auto_amount,
                       updated_by, updated_at
                FROM policy_rules
                ORDER BY tool_name ASC
                """
            ).fetchall()
            risultati = []
            for r in rows:
                depts_raw = r["allowed_departments_json"]
                risultati.append(
                    {
                        "tool_name": r["tool_name"],
                        "allowed_roles": json.loads(r["allowed_roles_json"] or "[]"),
                        "allowed_agents": json.loads(r["allowed_agents_json"] or "[]"),
                        "allowed_departments": json.loads(depts_raw) if depts_raw is not None else None,
                        "base_autonomy": r["base_autonomy"],
                        "max_auto_amount": r["max_auto_amount"],
                        "updated_by": r["updated_by"],
                        "updated_at": r["updated_at"],
                    }
                )
            return risultati
    except sqlite3.OperationalError:
        return []


def salva_policy_rule_db(
    tool_name: str,
    allowed_roles: list[str],
    allowed_agents: list[str],
    allowed_departments: Optional[list[str]],
    base_autonomy: str,
    max_auto_amount: Optional[float] = None,
    updated_by: str = "sistema",
) -> None:
    """Inserisce o aggiorna una regola della Policy Matrix su SQLite."""
    global _POLICY_RULES_VERSION
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    depts_json = json.dumps(allowed_departments, ensure_ascii=False) if allowed_departments is not None else None
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO policy_rules
                (tool_name, allowed_roles_json, allowed_agents_json, allowed_departments_json,
                 base_autonomy, max_auto_amount, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tool_name) DO UPDATE SET
                allowed_roles_json = excluded.allowed_roles_json,
                allowed_agents_json = excluded.allowed_agents_json,
                allowed_departments_json = excluded.allowed_departments_json,
                base_autonomy = excluded.base_autonomy,
                max_auto_amount = excluded.max_auto_amount,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (
                tool_name,
                json.dumps(allowed_roles, ensure_ascii=False),
                json.dumps(allowed_agents, ensure_ascii=False),
                depts_json,
                base_autonomy,
                max_auto_amount,
                updated_by,
                ts,
            ),
        )
        conn.commit()
    _POLICY_RULES_VERSION += 1


def svuota_policy_rules_db() -> None:
    """Svuota `policy_rules` prima del ripristino alle regole di default."""
    global _POLICY_RULES_VERSION
    with db_conn.get_connection() as conn:
        conn.execute("DELETE FROM policy_rules")
        conn.commit()
    _POLICY_RULES_VERSION += 1


# ==============================================================================
# GESTIONE SESSIONI JWT & ACCOUNT LOCKOUT SOC
# ==============================================================================
def registra_sessione_jwt(jti: str, username: str, ip_address: str, expires_at_iso: str) -> None:
    """Registra una nuova sessione JWT attiva su SQLite."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO active_sessions
                (jti, username, ip_address, created_at, expires_at, revoked, revoked_by, revoked_at)
            VALUES (?, ?, ?, ?, ?, 0, NULL, NULL)
            """,
            (jti, username, ip_address or "unknown", now_str, expires_at_iso),
        )
        conn.commit()


def is_sessione_revocata(jti: str | None) -> bool:
    """Restituisce True se il `jti` risulta revocato su SQLite."""
    if not jti:
        return False
    try:
        with db_conn.get_connection() as conn:
            _assicura_tabelle_soc(conn)
            row = conn.execute(
                "SELECT revoked FROM active_sessions WHERE jti = ?",
                (jti,),
            ).fetchone()
            return bool(row and int(row["revoked"]) == 1)
    except sqlite3.OperationalError:
        return False


def revoca_sessione_jwt(jti: str, revoked_by: str) -> bool:
    """Invalida immediatamente una singola sessione JWT."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        cur = conn.execute(
            """
            UPDATE active_sessions
            SET revoked = 1, revoked_by = ?, revoked_at = ?
            WHERE jti = ? AND revoked = 0
            """,
            (revoked_by, now_str, jti),
        )
        conn.commit()
        return cur.rowcount > 0


def revoca_tutte_sessioni_utente(target_username: str, revoked_by: str, escludi_jti: str | None = None) -> int:
    """Invalida tutte le sessioni JWT attive di un utente."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        if escludi_jti:
            cur = conn.execute(
                """
                UPDATE active_sessions
                SET revoked = 1, revoked_by = ?, revoked_at = ?
                WHERE username = ? AND revoked = 0 AND jti != ?
                """,
                (revoked_by, now_str, target_username, escludi_jti),
            )
        else:
            cur = conn.execute(
                """
                UPDATE active_sessions
                SET revoked = 1, revoked_by = ?, revoked_at = ?
                WHERE username = ? AND revoked = 0
                """,
                (revoked_by, now_str, target_username),
            )
        conn.commit()
        return int(cur.rowcount)


def lista_sessioni_attive() -> list[dict[str, Any]]:
    """Restituisce le sessioni JWT non revocate e non ancora scadute."""
    now_utc = datetime.now(ZoneInfo("UTC"))
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        rows = conn.execute(
            """
            SELECT s.jti, s.username, s.ip_address, s.created_at, s.expires_at,
                   d.nome_completo, d.reparto, d.ruolo
            FROM active_sessions s
            LEFT JOIN dipendenti d ON d.username = s.username
            WHERE s.revoked = 0
            ORDER BY s.created_at DESC
            """
        ).fetchall()
        attive: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                exp_dt = datetime.fromisoformat(item["expires_at"])
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=ZoneInfo("UTC"))
                if exp_dt <= now_utc:
                    continue
                item["expires_at_display"] = exp_dt.astimezone(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                item["expires_at_display"] = item["expires_at"]
            attive.append(item)
        return attive


def verifica_stato_lockout(username: str) -> tuple[bool, int]:
    """Verifica se l'account è attualmente bloccato. Restituisce (bloccato, secondi_residui)."""
    uname = (username or "").strip().lower()
    if not uname:
        return False, 0

    now = datetime.now(TZ_ROME)
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        row = conn.execute(
            "SELECT failed_attempts, locked_until FROM account_lockouts WHERE LOWER(username) = ?",
            (uname,),
        ).fetchone()
        if not row or not row["locked_until"]:
            return False, 0

        try:
            lock_dt = datetime.fromisoformat(row["locked_until"])
            if lock_dt.tzinfo is None:
                lock_dt = lock_dt.replace(tzinfo=TZ_ROME)
        except ValueError:
            return False, 0

        if lock_dt > now:
            residui = max(1, int((lock_dt - now).total_seconds()))
            return True, residui

        conn.execute(
            "UPDATE account_lockouts SET failed_attempts = 0, locked_until = NULL WHERE LOWER(username) = ?",
            (uname,),
        )
        conn.commit()
        return False, 0


def registra_tentativo_login_fallito(
    username: str,
    ip_address: str,
    max_tentativi: int = MAX_FAILED_ATTEMPTS,
    durata_minuti: int = LOCKOUT_MINUTES,
) -> tuple[int, bool, int]:
    """
    Incrementa il contatore dei login falliti per lo username.
    Restituisce (tentativi_totali, appena_bloccato, secondi_blocco).
    """
    uname = (username or "").strip()
    now = datetime.now(TZ_ROME)
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        row = conn.execute(
            "SELECT failed_attempts FROM account_lockouts WHERE LOWER(username) = ?",
            (uname.lower(),),
        ).fetchone()
        tentativi = (int(row["failed_attempts"]) if row else 0) + 1
        bloccato = tentativi >= max_tentativi
        locked_until = (now + timedelta(minutes=durata_minuti)).isoformat(timespec="seconds") if bloccato else None

        conn.execute(
            """
            INSERT INTO account_lockouts (username, failed_attempts, locked_until, last_ip, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                failed_attempts = excluded.failed_attempts,
                locked_until = excluded.locked_until,
                last_ip = excluded.last_ip,
                updated_at = excluded.updated_at
            """,
            (uname, tentativi, locked_until, ip_address or "unknown", now_str),
        )
        conn.commit()
        return tentativi, bloccato, (durata_minuti * 60 if bloccato else 0)


def reset_lockout_account(username: str) -> bool:
    """Sblocca manualmente o dopo login riuscito un account."""
    uname = (username or "").strip().lower()
    if not uname:
        return False
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        cur = conn.execute(
            """
            UPDATE account_lockouts
            SET failed_attempts = 0, locked_until = NULL, updated_at = ?
            WHERE LOWER(username) = ?
            """,
            (now_str, uname),
        )
        conn.commit()
        return cur.rowcount > 0


def lista_account_bloccati() -> list[dict[str, Any]]:
    """Restituisce gli account bloccati o con tentativi falliti registrati."""
    now = datetime.now(TZ_ROME)
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        rows = conn.execute(
            """
            SELECT username, failed_attempts, locked_until, last_ip, updated_at
            FROM account_lockouts
            WHERE failed_attempts > 0 OR locked_until IS NOT NULL
            ORDER BY updated_at DESC
            """
        ).fetchall()
        risultati: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            is_locked = False
            locked_display = "-"
            if item["locked_until"]:
                try:
                    lock_dt = datetime.fromisoformat(item["locked_until"])
                    if lock_dt.tzinfo is None:
                        lock_dt = lock_dt.replace(tzinfo=TZ_ROME)
                    if lock_dt > now:
                        is_locked = True
                        locked_display = lock_dt.strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass
            item["is_locked"] = is_locked
            item["locked_until_display"] = locked_display
            risultati.append(item)
        return risultati


# ==============================================================================
# REFRESH TOKENS WITH ROTATION & REUSE DETECTION
# ==============================================================================
def salva_refresh_token(
    token_hash: str,
    family_id: str,
    username: str,
    ip_address: str,
    expires_at_iso: str,
) -> None:
    """Persist a hashed refresh token bound to a rotation family."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO refresh_tokens
                (token_hash, family_id, username, ip_address, created_at, expires_at, revoked, replaced_by_hash)
            VALUES (?, ?, ?, ?, ?, ?, 0, NULL)
            """,
            (token_hash, family_id, username, ip_address or "unknown", now_str, expires_at_iso),
        )
        conn.commit()


def ottieni_refresh_token(token_hash: str) -> Optional[dict[str, Any]]:
    """Fetch a hashed refresh token record from SQLite."""
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        row = conn.execute(
            """
            SELECT token_hash, family_id, username, ip_address, created_at, expires_at, revoked, replaced_by_hash
            FROM refresh_tokens
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        return dict(row) if row else None


def ruota_refresh_token_db(
    old_token_hash: str,
    new_token_hash: str,
    family_id: str,
    username: str,
    ip_address: str,
    new_expires_at_iso: str,
) -> None:
    """Atomically revoke old refresh token and store its rotated successor in the same family."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        conn.execute(
            """
            UPDATE refresh_tokens
            SET revoked = 1, replaced_by_hash = ?
            WHERE token_hash = ?
            """,
            (new_token_hash, old_token_hash),
        )
        conn.execute(
            """
            INSERT INTO refresh_tokens
                (token_hash, family_id, username, ip_address, created_at, expires_at, revoked, replaced_by_hash)
            VALUES (?, ?, ?, ?, ?, ?, 0, NULL)
            """,
            (new_token_hash, family_id, username, ip_address or "unknown", now_str, new_expires_at_iso),
        )
        conn.commit()


def revoca_famiglia_refresh_tokens(family_id: str) -> int:
    """Revoke every refresh token in a family (triggered on replay/reuse detection)."""
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        cur = conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE family_id = ? AND revoked = 0",
            (family_id,),
        )
        conn.commit()
        return int(cur.rowcount or 0)


def revoca_refresh_tokens_utente(username: str) -> int:
    """Revoke all active refresh tokens belonging to `username` (on logout or SOC action)."""
    with db_conn.get_connection() as conn:
        _assicura_tabelle_soc(conn)
        cur = conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE LOWER(username) = LOWER(?) AND revoked = 0",
            (username,),
        )
        conn.commit()
        return int(cur.rowcount or 0)