from __future__ import annotations

from src.core.db.connection import get_connection, hash_password


def inizializza_database() -> None:
    """
    Crea tutte le tabelle applicative (dipendenti, ruoli multipli, soluzioni, email,
    verbali, azioni HITL, fatture, audit log, policy_rules, active_sessions,
    account_lockouts, ACL documenti, CRM, chat interna/portale, blackboard,
    telemetria LLM, esecuzioni tool e log sync configurazioni) e popola il seed iniziale.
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

        # 6. Registro Fatture Attive (USCITA) e Passive (ENTRATA) agganciate al richiedente
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS fatture (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_fattura TEXT UNIQUE NOT NULL,
                importo REAL NOT NULL,
                stato TEXT NOT NULL DEFAULT 'DA_PAGARE',
                direzione TEXT NOT NULL DEFAULT 'USCITA',
                email_cliente TEXT,
                creato_da TEXT,
                descrizione TEXT,
                data_emissione TEXT,
                data_scadenza TEXT
            )
            """
        )
        colonne_fat = {row[1] for row in cursor.execute("PRAGMA table_info(fatture)").fetchall()}
        for col_name, col_def in (
            ("direzione", "TEXT NOT NULL DEFAULT 'USCITA'"),
            ("email_cliente", "TEXT"),
            ("creato_da", "TEXT"),
            ("descrizione", "TEXT"),
            ("data_emissione", "TEXT"),
            ("data_scadenza", "TEXT"),
        ):
            if col_name not in colonne_fat:
                cursor.execute(f"ALTER TABLE fatture ADD COLUMN {col_name} {col_def}")

        # 7. Mini-SIEM / Security Audit Log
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

        # 8. Policy Matrix dinamica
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

        # 9. Sessioni JWT attive & Revoca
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

        # 10. Account Lockout brute-force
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

        # 11. ACL granulare per singolo documento RAG
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS documenti_acl
            (
                filename TEXT PRIMARY KEY,
                reparti_autorizzati_json TEXT NOT NULL,
                ruoli_autorizzati_json TEXT NOT NULL,
                livello_riservatezza TEXT NOT NULL DEFAULT 'INTERNO',
                caricato_da TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        # 12. Profilo CRM unificato per cliente
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS clienti_crm
            (
                email_cliente TEXT PRIMARY KEY,
                ragione_sociale TEXT,
                tier_cliente TEXT NOT NULL DEFAULT 'STANDARD',
                note_storiche TEXT,
                ultimo_contatto TEXT
            )
            """
        )

        # 13. Memoria conversazionale persistente (Chat Interna & Checkpoint sessioni)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_interna_messaggi
            (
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

        # 14. Memoria conversazionale persistente Chat Portale Clienti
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

        # 15. Stato persistente dei task collaborativi multi-agente (Blackboard)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS task_collaborativi
            (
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

        # 16. Telemetria LLM Router & Load Balancing
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_telemetry_log
            (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                caller TEXT NOT NULL,
                username TEXT,
                complexity TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                endpoint TEXT,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                fallback_used INTEGER NOT NULL DEFAULT 0,
                success INTEGER NOT NULL DEFAULT 1,
                error_detail TEXT
            )
            """
        )

        # 17. Log esecuzioni Tool & Decisioni PEP/HITL
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_executions_log
            (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                username TEXT NOT NULL,
                role TEXT,
                department TEXT,
                agent_name TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                action_type TEXT NOT NULL,
                autonomy_level TEXT NOT NULL,
                risk_score TEXT NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0,
                outcome TEXT NOT NULL,
                detail TEXT
            )
            """
        )

        # 18. Log sincronizzazioni Config-as-Code (Catalogo, Policy, Utenti)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS config_sync_log
            (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                source_file TEXT NOT NULL,
                applied_by TEXT NOT NULL,
                summary_json TEXT NOT NULL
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

        # Allineamento opzionale colonna data_aggiornamento su ticket (eseguito ad ogni avvio)
        colonne_tk = {row[1] for row in cursor.execute("PRAGMA table_info(ticket)").fetchall()}
        if colonne_tk and "data_aggiornamento" not in colonne_tk:
            cursor.execute("ALTER TABLE ticket ADD COLUMN data_aggiornamento TEXT")

        conn.commit()