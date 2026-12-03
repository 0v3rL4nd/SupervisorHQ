from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

# ==============================================================================
# CONFIGURAZIONE PERCORSO DATABASE SQLITE
# ==============================================================================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.getenv("SUPERVISOR_DB_PATH", os.path.join(BASE_DIR, "supervisorhq.db"))
TZ_ROME = ZoneInfo("Europe/Rome")


def get_connection() -> sqlite3.Connection:
    """Apre una connessione SQLite con accesso alle colonne per nome (sqlite3.Row)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ==============================================================================
# SICUREZZA PASSWORD (PBKDF2-HMAC-SHA256)
# ==============================================================================
def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Genera un hash PBKDF2-HMAC-SHA256 con salt casuale (100.000 iterazioni)."""
    if salt is None:
        salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verifica_password(password: str, password_hash: str) -> bool:
    """Verifica la password in tempo costante per prevenire timing attack."""
    try:
        salt, _ = password_hash.split("$")
        return hmac.compare_digest(hash_password(password, salt), password_hash)
    except ValueError:
        return False


def _normalizza_ruolo_db(ruolo: str | None) -> str:
    """Normalizza i ruoli salvati su DB sui 3 valori canonici: admin, manager, operatore."""
    raw = (ruolo or "").strip()
    if raw.upper().startswith("ROLE_"):
        raw = raw[5:]
    val = raw.strip().lower()
    return val if val in {"admin", "manager", "operatore"} else "operatore"


# ==============================================================================
# INIZIALIZZAZIONE SCHEMA & MIGRAZIONI IDEMPOTENTI
# ==============================================================================
def inizializza_database() -> None:
    """
    Crea tutte le tabelle applicative (dipendenti, ruoli multipli, soluzioni, email,
    verbali, azioni HITL, audit log, policy_rules, active_sessions, account_lockouts)
    e popola il seed iniziale se vuoto.
    """
    with get_connection() as conn:
        cursor = conn.cursor()

        # 1. Dipendenti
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

        colonne_dip = {row[1] for row in cursor.execute("PRAGMA table_info(dipendenti)").fetchall()}
        for col_name, col_def in (
            ("email_aziendale", "TEXT"),
            ("google_token_path", "TEXT"),
            ("google_collegato", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in colonne_dip:
                cursor.execute(f"ALTER TABLE dipendenti ADD COLUMN {col_name} {col_def}")

        # 2. Assegnazioni multi-ruolo per reparto (tabella ponte N:M)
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

        # 3. Catalogo Soluzioni Aziendali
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

        # 4. Stato Email Elaborate (isolato per utente)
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

        # 5. Verbali di Riunione e Azioni HITL collegate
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

        colonne_az = {row[1] for row in cursor.execute("PRAGMA table_info(verbali_azioni)").fetchall()}
        for col_name in ("eseguito_da", "data_esecuzione", "assegnatario_username", "agente_competente"):
            if col_name not in colonne_az:
                cursor.execute(f"ALTER TABLE verbali_azioni ADD COLUMN {col_name} TEXT")

        # 6. Mini-SIEM / Security Audit Log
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

        # 7. Policy Matrix dinamica (Blocco 2)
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

        # 8. Sessioni JWT attive & Revoca (Blocco 3)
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

        # 9. Account Lockout brute-force (Blocco 3)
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

        # Seed Dipendenti (solo se la tabella è vuota)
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

        # Seed Soluzioni (solo se la tabella è vuota)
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

        conn.commit()


# ==============================================================================
# QUERY DIPENDENTI, RUOLI MULTIPLI & GOOGLE OAUTH
# ==============================================================================
def autentica_dipendente(username: str, password: str) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM dipendenti WHERE username = ?", (username,)).fetchone()
        if row and verifica_password(password, row["password_hash"]):
            return dict(row)
        return None


def ottieni_dipendente(username: str) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, username, nome_completo, ruolo, reparto,
                   email_aziendale, google_token_path, google_collegato
            FROM dipendenti
            WHERE username = ?
            """,
            (username,),
        ).fetchone()
        return dict(row) if row else None


def lista_dipendenti() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, username, nome_completo, ruolo, reparto,
                   email_aziendale, google_collegato
            FROM dipendenti
            ORDER BY nome_completo ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def ottieni_assegnazioni_dipendente(username: str) -> list[dict[str, str]]:
    """Restituisce tutte le coppie (ruolo, reparto) dell'utente, con fallback su `dipendenti`."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT ruolo, reparto FROM dipendenti_ruoli WHERE username = ? ORDER BY id ASC",
            (username,),
        ).fetchall()
        if rows:
            return [
                {"ruolo": _normalizza_ruolo_db(r["ruolo"]), "reparto": (r["reparto"] or "Generale").strip()}
                for r in rows
            ]

        dip = conn.execute("SELECT ruolo, reparto FROM dipendenti WHERE username = ?", (username,)).fetchone()
        if not dip:
            return []
        return [{"ruolo": _normalizza_ruolo_db(dip["ruolo"]), "reparto": (dip["reparto"] or "Generale").strip()}]


def imposta_assegnazioni_dipendente(username: str, assegnazioni: list[dict[str, str]]) -> list[dict[str, str]]:
    """Sostituisce le assegnazioni (ruolo, reparto) dell'utente e sincronizza il profilo primario."""
    pulite: list[dict[str, str]] = []
    viste: set[tuple[str, str]] = set()
    for item in assegnazioni:
        ruolo = _normalizza_ruolo_db(item.get("ruolo"))
        reparto = (item.get("reparto") or "Generale").strip()
        if (ruolo, reparto) not in viste:
            viste.add((ruolo, reparto))
            pulite.append({"ruolo": ruolo, "reparto": reparto})

    if not pulite:
        raise ValueError("Un dipendente deve avere almeno una assegnazione (ruolo, reparto).")

    with get_connection() as conn:
        conn.execute("DELETE FROM dipendenti_ruoli WHERE username = ?", (username,))
        conn.executemany(
            "INSERT INTO dipendenti_ruoli (username, ruolo, reparto) VALUES (?, ?, ?)",
            [(username, item["ruolo"], item["reparto"]) for item in pulite],
        )
        primaria = pulite[0]
        conn.execute(
            "UPDATE dipendenti SET ruolo = ?, reparto = ? WHERE username = ?",
            (primaria["ruolo"], primaria["reparto"], username),
        )
        conn.commit()
    return pulite


def aggiorna_google_dipendente(username: str, token_path: str, email_google: Optional[str] = None) -> bool:
    with get_connection() as conn:
        if email_google:
            cursor = conn.execute(
                """
                UPDATE dipendenti
                SET google_token_path = ?, google_collegato = 1, email_aziendale = ?
                WHERE username = ?
                """,
                (token_path, email_google, username),
            )
        else:
            cursor = conn.execute(
                "UPDATE dipendenti SET google_token_path = ?, google_collegato = 1 WHERE username = ?",
                (token_path, username),
            )
        conn.commit()
        return cursor.rowcount > 0

def crea_dipendente(
    username: str,
    password: str,
    nome_completo: str,
    ruolo: str = "operatore",
    reparto: str = "Generale",
) -> dict[str, Any]:
    """Crea un nuovo dipendente con password PBKDF2 e assegnazione iniziale (ruolo, reparto)."""
    uname = (username or "").strip()
    if not uname:
        raise ValueError("Lo username è obbligatorio.")
    if len((password or "").strip()) < 8:
        raise ValueError("La password deve contenere almeno 8 caratteri.")

    ruolo_norm = _normalizza_ruolo_db(ruolo)
    reparto_clean = (reparto or "Generale").strip() or "Generale"
    nome_clean = (nome_completo or uname).strip() or uname
    pwd_hash = hash_password(password.strip())

    with get_connection() as conn:
        esistente = conn.execute(
            "SELECT 1 FROM dipendenti WHERE LOWER(username) = ?",
            (uname.lower(),),
        ).fetchone()
        if esistente:
            raise ValueError(f"Lo username '{uname}' è già registrato.")

        conn.execute(
            """
            INSERT INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto)
            VALUES (?, ?, ?, ?, ?)
            """,
            (uname, pwd_hash, nome_clean, ruolo_norm, reparto_clean),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO dipendenti_ruoli (username, ruolo, reparto)
            VALUES (?, ?, ?)
            """,
            (uname, ruolo_norm, reparto_clean),
        )
        conn.commit()

    return {
        "username": uname,
        "nome_completo": nome_clean,
        "ruolo": ruolo_norm,
        "reparto": reparto_clean,
        "assegnazioni": [{"ruolo": ruolo_norm, "reparto": reparto_clean}],
    }


def elimina_dipendente(username: str) -> bool:
    """Elimina un dipendente, le sue assegnazioni multi-ruolo e revoca le eventuali sessioni attive."""
    uname = (username or "").strip()
    if not uname:
        return False
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
        conn.execute("DELETE FROM dipendenti_ruoli WHERE username = ?", (uname,))
        conn.execute("DELETE FROM account_lockouts WHERE LOWER(username) = ?", (uname.lower(),))
        conn.execute(
            """
            UPDATE active_sessions
            SET revoked = 1, revoked_by = 'user_deleted', revoked_at = ?
            WHERE username = ? AND revoked = 0
            """,
            (now_str, uname),
        )
        cur = conn.execute("DELETE FROM dipendenti WHERE username = ?", (uname,))
        conn.commit()
        return cur.rowcount > 0

# ==============================================================================
# STATO EMAIL ELABORATE (ISOLAMENTO PER UTENTE)
# ==============================================================================
def ottieni_email_elaborata(username: str, msg_id: str) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT stato_ai, reparto_ai, risposta_ai FROM email_elaborate WHERE username = ? AND msg_id = ?",
            (username, msg_id),
        ).fetchone()
        return dict(row) if row else None


def salva_email_elaborata(username: str, msg_id: str, stato_ai: str, reparto_ai: str, risposta_ai: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO email_elaborate (username, msg_id, stato_ai, reparto_ai, risposta_ai)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(username, msg_id) DO UPDATE SET
                stato_ai = excluded.stato_ai,
                reparto_ai = excluded.reparto_ai,
                risposta_ai = excluded.risposta_ai,
                data_elaborazione = CURRENT_TIMESTAMP
            """,
            (username, msg_id, stato_ai, reparto_ai, risposta_ai),
        )
        conn.commit()


def elimina_email_elaborata(username: str, msg_id: str) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM email_elaborate WHERE username = ? AND msg_id = ?", (username, msg_id))
        conn.commit()


# ==============================================================================
# CRUD SOLUZIONI AZIENDALI
# ==============================================================================
def ottieni_tutte_le_soluzioni() -> list[dict]:
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM soluzioni ORDER BY id ASC").fetchall()]


def crea_soluzione(titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO soluzioni (titolo, descrizione, prezzo, icona, prompt_precompilato) VALUES (?, ?, ?, ?, ?)",
            (titolo, descrizione, prezzo, icona, prompt_precompilato),
        )
        conn.commit()
        return int(cur.lastrowid)


def aggiorna_soluzione(
    soluzione_id: int, titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str
) -> bool:
    with get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE soluzioni
            SET titolo = ?, descrizione = ?, prezzo = ?, icona = ?, prompt_precompilato = ?
            WHERE id = ?
            """,
            (titolo, descrizione, prezzo, icona, prompt_precompilato, soluzione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def elimina_soluzione(soluzione_id: int) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM soluzioni WHERE id = ?", (soluzione_id,))
        conn.commit()
        return cur.rowcount > 0


# ==============================================================================
# CRUD VERBALI DI RIUNIONE & AZIONI HITL
# ==============================================================================
def salva_verbale_con_azioni(
    username: str,
    titolo: str,
    fonte: str,
    testo_originale: str,
    riepilogo: str,
    azioni: list[dict],
) -> int:
    """Salva un verbale e tutte le azioni estratte in stato iniziale DA_CONFERMARE."""
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO verbali (username_creatore, titolo, fonte, testo_originale, riepilogo) VALUES (?, ?, ?, ?, ?)",
            (username, titolo, fonte, testo_originale, riepilogo),
        )
        verbale_id = int(cur.lastrowid)
        for az in azioni:
            conn.execute(
                """
                INSERT INTO verbali_azioni
                (verbale_id, tipo, descrizione, payload_json, stato, assegnatario_username, agente_competente)
                VALUES (?, ?, ?, ?, 'DA_CONFERMARE', ?, ?)
                """,
                (
                    verbale_id,
                    az["tipo"],
                    az["descrizione"],
                    json.dumps(az.get("payload", {}), ensure_ascii=False),
                    az.get("assegnatario_username") or username,
                    az.get("agente_competente") or "AGENTE_OPERATIVO",
                ),
            )
        conn.commit()
        return verbale_id


def lista_verbali(username: str | None = None, is_admin: bool = False) -> list[dict]:
    """Restituisce i verbali filtrando le azioni per assegnatario (admin vede tutto)."""
    with get_connection() as conn:
        verbali_rows = conn.execute("SELECT * FROM verbali ORDER BY data_creazione DESC").fetchall()
        risultato = []
        for v in verbali_rows:
            v_dict = dict(v)
            if is_admin or not username:
                azioni_rows = conn.execute(
                    "SELECT * FROM verbali_azioni WHERE verbale_id = ? ORDER BY id ASC",
                    (v_dict["id"],),
                ).fetchall()
            else:
                azioni_rows = conn.execute(
                    """
                    SELECT * FROM verbali_azioni
                    WHERE verbale_id = ? AND assegnatario_username = ?
                    ORDER BY id ASC
                    """,
                    (v_dict["id"], username),
                ).fetchall()
                if not azioni_rows:
                    continue

            v_dict["azioni"] = [{**dict(a), "payload": json.loads(a["payload_json"])} for a in azioni_rows]
            risultato.append(v_dict)
        return risultato


def ottieni_azione_verbale(azione_id: int) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM verbali_azioni WHERE id = ?", (azione_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d["payload_json"])
        return d


def aggiorna_stato_azione_verbale(
    azione_id: int, stato: str, esito: str, eseguito_da: str | None = None
) -> bool:
    with get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE verbali_azioni
            SET stato = ?, esito = ?, eseguito_da = ?, data_esecuzione = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (stato, esito, eseguito_da, azione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def aggiorna_azione_verbale(
    azione_id: int, descrizione: str | None = None, payload: dict | None = None
) -> bool:
    """Aggiorna descrizione/payload di un'azione e la riporta in DA_CONFERMARE."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT descrizione, payload_json FROM verbali_azioni WHERE id = ?",
            (azione_id,),
        ).fetchone()
        if not row:
            return False

        nuova_desc = descrizione if descrizione is not None else row["descrizione"]
        nuovo_payload = json.dumps(payload, ensure_ascii=False) if payload is not None else row["payload_json"]
        cur = conn.execute(
            """
            UPDATE verbali_azioni
            SET descrizione = ?, payload_json = ?, stato = 'DA_CONFERMARE', esito = NULL
            WHERE id = ?
            """,
            (nuova_desc, nuovo_payload, azione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def elimina_verbale(verbale_id: int) -> bool:
    with get_connection() as conn:
        conn.execute("DELETE FROM verbali_azioni WHERE verbale_id = ?", (verbale_id,))
        cur = conn.execute("DELETE FROM verbali WHERE id = ?", (verbale_id,))
        conn.commit()
        return cur.rowcount > 0


# ==============================================================================
# MINI-SIEM: AUDIT LOG DI SICUREZZA & TICKET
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
        with get_connection() as conn:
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
    with get_connection() as conn:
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
    with get_connection() as conn:
        totale = conn.execute("SELECT COUNT(*) FROM security_audit_log").fetchone()[0]
        alto = conn.execute(
            "SELECT COUNT(*) FROM security_audit_log WHERE livello_rischio IN ('ALTO', 'CRITICO')"
        ).fetchone()[0]
        dlp = conn.execute("SELECT COUNT(*) FROM security_audit_log WHERE modulo = 'OUTPUT_DLP'").fetchone()[0]
        return {"totale_eventi": totale, "rischio_alto": alto, "violazioni_dlp": dlp}


def lista_tutti_ticket() -> list[dict[str, Any]]:
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, codice_ticket, email_cliente, problema, priorita,
                       stato, data_creazione, data_aggiornamento
                FROM ticket
                ORDER BY id DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]
    except sqlite3.OperationalError:
        return []


# ==============================================================================
# POLICY MATRIX DINAMICA SU SQLITE (BLOCCO 2)
# ==============================================================================
def lista_policy_rules_db() -> list[dict[str, Any]]:
    """Restituisce tutte le regole salvate nella tabella `policy_rules`."""
    try:
        with get_connection() as conn:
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
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    depts_json = json.dumps(allowed_departments, ensure_ascii=False) if allowed_departments is not None else None
    with get_connection() as conn:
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


def svuota_policy_rules_db() -> None:
    """Svuota `policy_rules` prima del ripristino alle regole di default."""
    with get_connection() as conn:
        conn.execute("DELETE FROM policy_rules")
        conn.commit()


# ==============================================================================
# GESTIONE SESSIONI JWT & ACCOUNT LOCKOUT SOC (BLOCCO 3)
# ==============================================================================
def registra_sessione_jwt(jti: str, username: str, ip_address: str, expires_at_iso: str) -> None:
    """Registra una nuova sessione JWT attiva su SQLite."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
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
        with get_connection() as conn:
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
    with get_connection() as conn:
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
    with get_connection() as conn:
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
    with get_connection() as conn:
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
    with get_connection() as conn:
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

        # Lockout scaduto: pulizia automatica
        conn.execute(
            "UPDATE account_lockouts SET failed_attempts = 0, locked_until = NULL WHERE LOWER(username) = ?",
            (uname,),
        )
        conn.commit()
        return False, 0


def registra_tentativo_login_fallito(
    username: str,
    ip_address: str,
    max_tentativi: int = 5,
    durata_minuti: int = 15,
) -> tuple[int, bool, int]:
    """
    Incrementa il contatore dei login falliti per lo username.
    Restituisce (tentativi_totali, appena_bloccato, secondi_blocco).
    """
    uname = (username or "").strip()
    now = datetime.now(TZ_ROME)
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    with get_connection() as conn:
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
    with get_connection() as conn:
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
    with get_connection() as conn:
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