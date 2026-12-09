import operator
from typing import Annotated, Any, Dict, List, Optional, TypedDict


class PraticaUfficioState(TypedDict):
    # --- 1. DATI IN INGRESSO ---
    email_in_ingresso: str  # L'email ricevuta dal cliente
    mittente: str  # Indirizzo email del cliente

    # --- 2. DELEGA E COORDINAMENTO DEL SUPERVISORE ---
    prossimo_reparto: str  # "AMMINISTRAZIONE", "COMMERCIALE", "ASSISTENZA", "AGENDA", "SEGRETERIA_RISPONDE", "RISPOSTA_FINALE"
    reparto_corrente: Optional[str]  # Reparto attualmente in esecuzione
    coda_reparti: List[str]  # Reparti residui da attivare dopo quello corrente
    motivo_assegnazione: str  # Spiegazione del task per il collega (es. "Fai preventivo per 10 PC")
    dati_estratti: Dict[str, Any]  # Dati strutturati (es. {"quantita": 10, "data_scadenza": "2026-12-01"})

    # --- 3. LAVORAZIONE DEI REPARTI ---
    esito_reparto: Optional[str]  # Il report dell'ultimo collega al termine del suo lavoro
    contributi_reparti: List[str]  # Raccolta ordinata dei contributi di tutti i reparti coinvolti
    status_pratica: str  # "DA_SMISTARE", "IN_LAVORAZIONE", "PRONTO_PER_RISPOSTA", "COMPLETATA", "BLOCCATA_SICUREZZA", "ERRORE"

    # --- 4. OUTPUT FINALE ---
    risposta_coordinata: Optional[str]  # L'email finale creata dalla Segreteria per il cliente

    # Annotated + operator.add impedisce la sovrascrittura, accumulando i messaggi.
    storico_conversazione: Annotated[list[str], operator.add]

    # Flag per inibire le email doppie
    invia_email_finale: bool

    dati_acquisto: dict

    # Flag per approvazione HITL nei nodi/tool
    hitl_approved: Optional[bool]

    # Flag per evitare doppi record nella Blackboard quando il router chiamante traccia già il canale
    traccia_blackboard: Optional[bool]