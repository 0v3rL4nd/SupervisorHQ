import getpass
import sys

from src.core.database import (
    get_connection,
    hash_password,
    inizializza_database,
    registra_evento_sicurezza,
)


def main() -> None:
    inizializza_database()

    print("=== Creazione / Promozione Utente Admin (SupervisorHQ) ===")
    username = input("Username: ").strip()
    if not username:
        print("Errore: lo username non può essere vuoto.")
        sys.exit(1)

    nome_completo = input("Nome completo (es. Luca Bianchi): ").strip() or username
    reparto = input("Reparto primario [Direzione]: ").strip() or "Direzione"

    password = getpass.getpass("Password (min. 8 caratteri): ").strip()
    conferma = getpass.getpass("Conferma password: ").strip()

    if len(password) < 8:
        print("Errore: la password deve contenere almeno 8 caratteri.")
        sys.exit(1)
    if password != conferma:
        print("Errore: le password non coincidono.")
        sys.exit(1)

    pwd_hash = hash_password(password)

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto)
            VALUES (?, ?, ?, 'admin', ?)
            ON CONFLICT(username) DO UPDATE SET
                password_hash = excluded.password_hash,
                nome_completo = excluded.nome_completo,
                ruolo = 'admin',
                reparto = excluded.reparto
            """,
            (username, pwd_hash, nome_completo, reparto),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO dipendenti_ruoli (username, ruolo, reparto)
            VALUES (?, 'admin', ?)
            """,
            (username, reparto),
        )
        conn.commit()

    registra_evento_sicurezza(
        modulo="RBAC_ADMIN",
        livello_rischio="ALTO",
        azione="ADMIN_CREATED_CLI",
        dettaglio=f"Account admin '{username}' creato/aggiornato da linea di comando (reparto={reparto}).",
        utente_o_mittente="cli_operator",
        contesto="create_admin.py",
    )

    print(f"\n✅ Utente admin '{username}' configurato correttamente (ruolo=admin, reparto={reparto}).")


if __name__ == "__main__":
    main()