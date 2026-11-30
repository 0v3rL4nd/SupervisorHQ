from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from src.core.config import BASE_DIR, DEFAULT_DB_PATH
from src.core.db import connection as db_conn
from src.core.security.passwords import hash_password

logger = logging.getLogger(__name__)


def _ensure_columns(cursor: sqlite3.Cursor, table: str, columns: tuple[tuple[str, str], ...]) -> None:
    """Idempotently add missing columns to an existing SQLite table."""
    existing = {row[1] for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def _create_users_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS dipendenti (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            nome_completo TEXT NOT NULL,
            ruolo TEXT NOT NULL DEFAULT 'operatore',
            reparto TEXT NOT NULL,
            email_aziendale TEXT,
            google_token_path TEXT,
            google_collegato INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    _ensure_columns(
        cursor,
        "dipendenti",
        (
            ("email_aziendale", "TEXT"),
            ("google_token_path", "TEXT"),
            ("google_collegato", "INTEGER NOT NULL DEFAULT 0"),
        ),
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS dipendenti_ruoli (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            ruolo TEXT NOT NULL,
            reparto TEXT NOT NULL,
            UNIQUE(username, ruolo, reparto),
            FOREIGN KEY (username) REFERENCES dipendenti(username) ON DELETE CASCADE
        )
        """
    )


def _create_catalog_and_email_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS soluzioni (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titolo TEXT NOT NULL,
            descrizione TEXT NOT NULL,
            prezzo TEXT NOT NULL,
            icona TEXT NOT NULL DEFAULT '🚀',
            prompt_precompilato TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS email_elaborate (
            username TEXT NOT NULL,
            msg_id TEXT NOT NULL,
            stato_ai TEXT NOT NULL,
            reparto_ai TEXT,
            risposta_ai TEXT,
            data_elaborazione TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (username, msg_id)
        )
        """
    )


def _create_minutes_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS verbali (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username_creatore TEXT NOT NULL,
            titolo TEXT NOT NULL,
            fonte TEXT NOT NULL DEFAULT 'TESTO',
            testo_originale TEXT NOT NULL,
            riepilogo TEXT,
            data_creazione TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS verbali_azioni (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verbale_id INTEGER NOT NULL,
            tipo TEXT NOT NULL,
            descrizione TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            stato TEXT NOT NULL DEFAULT 'DA_CONFERMARE',
            esito TEXT,
            data_creazione TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (verbale_id) REFERENCES verbali (id) ON DELETE CASCADE
        )
        """
    )
    _ensure_columns(
        cursor,
        "verbali_azioni",
        (
            ("eseguito_da", "TEXT"),
            ("data_esecuzione", "TEXT"),
            ("assegnatario_username", "TEXT"),
            ("agente_competente", "TEXT"),
        ),
    )


def ensure_fatture_table(conn: sqlite3.Connection) -> None:
    """Create and migrate the unified `fatture` table with canonical ATTIVA/PASSIVA accounting types."""
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS fatture (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero_fattura TEXT UNIQUE NOT NULL,
            importo REAL NOT NULL,
            stato TEXT NOT NULL DEFAULT 'DA_PAGARE',
            direzione TEXT NOT NULL DEFAULT 'ATTIVA',
            email_cliente TEXT,
            creato_da TEXT,
            descrizione TEXT,
            data_emissione TEXT,
            data_scadenza TEXT
        )
        """
    )
    _ensure_columns(
        cursor,
        "fatture",
        (
            ("direzione", "TEXT NOT NULL DEFAULT 'ATTIVA'"),
            ("email_cliente", "TEXT"),
            ("creato_da", "TEXT"),
            ("descrizione", "TEXT"),
            ("data_emissione", "TEXT"),
            ("data_scadenza", "TEXT"),
        ),
    )
    # Idempotent one-time migration from legacy ambiguous document-direction labels:
    # legacy 'USCITA' (FA-* active customer invoices) -> 'ATTIVA' (cash inflow +)
    # legacy 'ENTRATA' (FP-* passive supplier invoices) -> 'PASSIVA' (cash outflow -)
    cursor.execute(
        """
        UPDATE fatture
        SET direzione = CASE
            WHEN UPPER(COALESCE(direzione, '')) = 'ENTRATA' OR UPPER(numero_fattura) LIKE 'FP-%' THEN 'PASSIVA'
            WHEN UPPER(COALESCE(direzione, '')) IN ('USCITA', '') THEN 'ATTIVA'
            ELSE UPPER(direzione)
        END
        WHERE UPPER(COALESCE(direzione, '')) NOT IN ('ATTIVA', 'PASSIVA')
        """
    )


def ensure_ticket_table(conn: sqlite3.Connection) -> None:
    """Create and migrate the unified `ticket` table."""
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codice_ticket TEXT UNIQUE NOT NULL,
            email_cliente TEXT NOT NULL,
            problema TEXT NOT NULL,
            priorita TEXT NOT NULL DEFAULT 'MEDIA',
            stato TEXT NOT NULL DEFAULT 'APERTO',
            data_creazione TEXT NOT NULL,
            data_aggiornamento TEXT
        )
        """
    )
    _ensure_columns(cursor, "ticket", (("data_aggiornamento", "TEXT"),))


def _create_billing_and_ticket_tables(conn: sqlite3.Connection) -> None:
    ensure_fatture_table(conn)
    ensure_ticket_table(conn)


def _create_security_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS security_audit_log (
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
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS policy_rules (
            tool_name TEXT PRIMARY KEY,
            allowed_roles_json TEXT NOT NULL,
            allowed_agents_json TEXT NOT NULL,
            allowed_departments_json TEXT,
            base_autonomy TEXT NOT NULL DEFAULT 'SINGLE_APPROVAL',
            max_auto_amount REAL,
            updated_by TEXT,
            updated_at TEXT
        )
        """
    )
    cursor.execute(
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
    cursor.execute(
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
    cursor.execute(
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
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_refresh_tokens_family ON refresh_tokens(family_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(username)")
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rate_limit_hits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            hit_ts REAL NOT NULL
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_rate_limit_key_ts ON rate_limit_hits(ip, endpoint, hit_ts)")
    cursor.execute(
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
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS config_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            created_by TEXT NOT NULL,
            source TEXT NOT NULL,
            summary TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            diff_json TEXT NOT NULL
        )
        """
    )


def _create_memory_and_crm_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS documenti_acl (
            filename TEXT PRIMARY KEY,
            reparti_autorizzati_json TEXT NOT NULL,
            ruoli_autorizzati_json TEXT NOT NULL,
            livello_riservatezza TEXT NOT NULL DEFAULT 'INTERNO',
            caricato_da TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS clienti_crm (
            email_cliente TEXT PRIMARY KEY,
            ragione_sociale TEXT,
            tier_cliente TEXT NOT NULL DEFAULT 'STANDARD',
            note_storiche TEXT,
            ultimo_contatto TEXT
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_interna_messaggi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            session_id TEXT NOT NULL DEFAULT 'default',
            ruolo_msg TEXT NOT NULL,
            contenuto TEXT NOT NULL,
            agenti_coinvolti_json TEXT,
            latency_ms INTEGER,
            created_at TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS task_collaborativi (
            task_id TEXT PRIMARY KEY,
            richiedente TEXT NOT NULL,
            stato TEXT NOT NULL DEFAULT 'IN_CORSO',
            obiettivo_globale TEXT DEFAULT '',
            piano_json TEXT NOT NULL DEFAULT '[]',
            contributi_json TEXT NOT NULL DEFAULT '{}',
            delegation_chain_json TEXT NOT NULL DEFAULT '[]',
            iterazioni INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS portal_chat_messaggi
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email_cliente TEXT NOT NULL,
            session_id TEXT NOT NULL DEFAULT 'default',
            ruolo_msg TEXT NOT NULL,
            contenuto TEXT NOT NULL,
            allegato_nome TEXT,
            azione_proposta_json TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def _create_kb_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_file TEXT UNIQUE NOT NULL,
            titolo TEXT NOT NULL,
            classification TEXT NOT NULL DEFAULT 'INTERNO',
            allowed_roles_json TEXT NOT NULL,
            allowed_departments_json TEXT NOT NULL,
            uploaded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES kb_documents(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            embedding_json TEXT
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(document_id)")


def _create_async_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS background_jobs (
            job_id TEXT PRIMARY KEY,
            job_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            payload_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT,
            error_msg TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_retries INTEGER NOT NULL DEFAULT 3,
            next_run_at TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_bg_jobs_status ON background_jobs(status, next_run_at)")
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS idempotency_keys (
            idem_key TEXT NOT NULL,
            endpoint_signature TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (idem_key, endpoint_signature)
        )
        """
    )


def _seed_database(cursor: sqlite3.Cursor) -> None:
    """Populate default users and catalog solutions when the database is empty."""
    cursor.execute("SELECT COUNT(*) FROM dipendenti")
    if cursor.fetchone()[0] == 0:
        dipendenti_iniziali = [
            ("admin", hash_password("Supervisor2026!"), "Amministratore Sistema", "admin", "Direzione"),
            ("mario.rossi", hash_password("Commerciale2026!"), "Mario Rossi", "operatore", "Commerciale"),
            ("giulia.bianchi", hash_password("Supporto2026!"), "Giulia Bianchi", "operatore", "Assistenza Tecnica"),
            ("elena.conti", hash_password("Contabilita2026!"), "Elena Conti", "manager", "Amministrazione"),
            ("laura.verdi", hash_password("Segreteria2026!"), "Laura Verdi", "operatore", "Segreteria"),
            ("sec.analyst", hash_password("Sicurezza2026!"), "Marco Neri (SOC)", "operatore", "Sicurezza"),
            ("sec.manager", hash_password("SecManager2026!"), "Sara Esposito (CISO)", "manager", "Sicurezza"),
        ]
        cursor.executemany(
            "INSERT INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto) VALUES (?, ?, ?, ?, ?)",
            dipendenti_iniziali,
        )
        cursor.executemany(
            "INSERT OR IGNORE INTO dipendenti_ruoli (username, ruolo, reparto) VALUES (?, ?, ?)",
            [(u, r, rep) for u, _, _, r, rep in dipendenti_iniziali],
        )

    cursor.execute("SELECT COUNT(*) FROM soluzioni")
    if cursor.fetchone()[0] == 0:
        soluzioni_iniziali = [
            (
                "Licenze Enterprise Suite",
                "Accesso completo alla piattaforma aziendale con attivazione immediata, fatturazione automatica e invio Product Key via PDF.",
                "Preventivi su misura",
                "🚀",
                "Vorrei un preventivo per l'acquisto di 3 licenze Enterprise Suite.",
            ),
            (
                "Assistenza Tecnica RAG",
                "Risoluzione rapida di errori, configurazioni e procedure consultando direttamente i manuali tecnici ufficiali.",
                "Inclusa nel piano",
                "🛠️",
                "Ho un problema tecnico durante la configurazione del software, potete aiutarmi?",
            ),
            (
                "Demo & Consulenza Live",
                "Prenota una call con i nostri specialisti direttamente su Google Calendar con invito Meet automatico.",
                "Prima call gratuita",
                "📅",
                "Vorrei fissare una riunione dimostrativa giovedì prossimo alle 15:00.",
            ),
        ]
        cursor.executemany(
            "INSERT INTO soluzioni (titolo, descrizione, prezzo, icona, prompt_precompilato) VALUES (?, ?, ?, ?, ?)",
            soluzioni_iniziali,
        )


def _migrate_legacy_fatture_db(conn: sqlite3.Connection) -> None:
    """One-time migration from legacy standalone `fatture.db` into the default production database."""
    try:
        current_db = Path(db_conn.DB_PATH).resolve()
        default_db = Path(DEFAULT_DB_PATH).resolve()
    except Exception:
        return

    if current_db != default_db:
        return

    legacy_path = Path(BASE_DIR) / "fatture.db"
    if not legacy_path.is_file():
        return

    if conn.execute("SELECT COUNT(*) FROM fatture").fetchone()[0] > 0:
        return

    try:
        with sqlite3.connect(str(legacy_path), timeout=5.0) as legacy_conn:
            legacy_conn.row_factory = sqlite3.Row
            cols = {r[1] for r in legacy_conn.execute("PRAGMA table_info(fatture)").fetchall()}
            if not cols:
                return
            rows = legacy_conn.execute("SELECT * FROM fatture").fetchall()
            for r in rows:
                data = dict(r)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fatture
                        (numero_fattura, importo, stato, direzione, email_cliente,
                         creato_da, descrizione, data_emissione, data_scadenza)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        data.get("numero_fattura"),
                        data.get("importo"),
                        data.get("stato") or "DA_PAGARE",
                        data.get("direzione") or "USCITA",
                        data.get("email_cliente"),
                        data.get("creato_da"),
                        data.get("descrizione"),
                        data.get("data_emissione"),
                        data.get("data_scadenza"),
                    ),
                )
        if rows:
            logger.info("Migrated %d invoice rows from legacy fatture.db into supervisorhq.db.", len(rows))
    except Exception as exc:
        logger.warning("Skipping legacy fatture.db migration: %s", exc)


def inizializza_database() -> None:
    """Create all application SQLite tables, migrate legacy invoices if needed, and seed initial records."""
    with db_conn.get_connection() as conn:
        cursor = conn.cursor()
        _create_users_tables(cursor)
        _create_catalog_and_email_tables(cursor)
        _create_minutes_tables(cursor)
        _create_billing_and_ticket_tables(conn)
        _create_security_tables(cursor)
        _create_memory_and_crm_tables(cursor)
        _create_kb_tables(cursor)
        _create_async_tables(cursor)
        _seed_database(cursor)
        _migrate_legacy_fatture_db(conn)
        conn.commit()