"""SQLite persistence layer package exporting connection, schema, and domain repositories."""

from src.core.db.connection import BASE_DIR, DB_PATH, TZ_ROME, get_connection
from src.core.db.security_repo import (
    is_sessione_revocata,
    lista_account_bloccati,
    lista_eventi_sicurezza,
    lista_policy_rules_db,
    lista_sessioni_attive,
    registra_evento_sicurezza,
    registra_sessione_jwt,
    registra_tentativo_login_fallito,
    reset_lockout_account,
    revoca_sessione_jwt,
    revoca_tutte_sessioni_utente,
    salva_policy_rule_db,
    statistiche_sicurezza,
    svuota_policy_rules_db,
    verifica_stato_lockout,
)
from src.core.db.acl_repo import (
    imposta_acl_documento,
    ottieni_acl_documento,
    utente_puo_leggere_documento,
)
from src.core.db.catalog_repo import (
    aggiorna_soluzione,
    crea_soluzione,
    elimina_soluzione,
    ottieni_tutte_le_soluzioni,
)
from src.core.db.chat_blackboard_repo import (
    lista_task_collaborativi,
    ottieni_storico_chat_interna,
    salva_messaggio_chat_interna,
    salva_stato_blackboard,
)
from src.core.db.crm_repo import (
    aggiorna_profilo_crm,
    lista_clienti_crm,
    ottieni_contesto_crm_cliente,
)
from src.core.db.email_state_repo import (
    elimina_email_elaborata,
    ottieni_email_elaborata,
    salva_email_elaborata,
)
from src.core.db.minutes import (
    aggiorna_azione_verbale,
    aggiorna_stato_azione_verbale,
    elimina_verbale,
    lista_verbali,
    ottieni_azione_verbale,
    salva_verbale_con_azioni,
)
from src.core.db.ticket_repo import (
    get_ticket_by_code,
    lista_tutti_ticket,
)
from src.core.db.schema import (
    ensure_fatture_table,
    ensure_ticket_table,
    inizializza_database,
)
from src.core.db.users import (
    aggiorna_google_dipendente,
    autentica_dipendente,
    crea_dipendente,
    elimina_dipendente,
    imposta_assegnazioni_dipendente,
    lista_dipendenti,
    ottieni_assegnazioni_dipendente,
    ottieni_dipendente,
)

__all__ = [
    "BASE_DIR",
    "DB_PATH",
    "TZ_ROME",
    "get_connection",
    "ensure_fatture_table",
    "ensure_ticket_table",
    "inizializza_database",
    "autentica_dipendente",
    "ottieni_dipendente",
    "lista_dipendenti",
    "ottieni_assegnazioni_dipendente",
    "imposta_assegnazioni_dipendente",
    "aggiorna_google_dipendente",
    "crea_dipendente",
    "elimina_dipendente",
    "ottieni_email_elaborata",
    "salva_email_elaborata",
    "elimina_email_elaborata",
    "ottieni_tutte_le_soluzioni",
    "crea_soluzione",
    "aggiorna_soluzione",
    "elimina_soluzione",
    "salva_verbale_con_azioni",
    "lista_verbali",
    "ottieni_azione_verbale",
    "aggiorna_stato_azione_verbale",
    "aggiorna_azione_verbale",
    "elimina_verbale",
    "registra_evento_sicurezza",
    "lista_eventi_sicurezza",
    "statistiche_sicurezza",
    "lista_tutti_ticket",
    "get_ticket_by_code",
    "lista_policy_rules_db",
    "salva_policy_rule_db",
    "svuota_policy_rules_db",
    "registra_sessione_jwt",
    "is_sessione_revocata",
    "revoca_sessione_jwt",
    "revoca_tutte_sessioni_utente",
    "lista_sessioni_attive",
    "verifica_stato_lockout",
    "registra_tentativo_login_fallito",
    "reset_lockout_account",
    "lista_account_bloccati",
    "imposta_acl_documento",
    "ottieni_acl_documento",
    "utente_puo_leggere_documento",
    "aggiorna_profilo_crm",
    "ottieni_contesto_crm_cliente",
    "lista_clienti_crm",
    "salva_messaggio_chat_interna",
    "ottieni_storico_chat_interna",
    "salva_stato_blackboard",
    "lista_task_collaborativi",
]