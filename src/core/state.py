from __future__ import annotations

import operator
from typing import Annotated, Any, Dict, List, Optional, TypedDict


class PraticaUfficioState(TypedDict, total=False):
    # --- 1. Incoming request ---
    email_in_ingresso: str
    mittente: str

    # --- 2. Supervisor delegation & multi-department queue ---
    prossimo_reparto: str
    reparto_corrente: Optional[str]
    coda_reparti: List[str]
    motivo_assegnazione: str
    dati_estratti: Dict[str, Any]

    # --- 3. Department execution outputs ---
    esito_reparto: Optional[str]
    contributi_reparti: List[str]
    status_pratica: str

    # --- 4. Final output & history ---
    risposta_coordinata: Optional[str]
    storico_conversazione: Annotated[list[str], operator.add]

    # --- 5. Execution flags & identity context ---
    invia_email_finale: bool
    dati_acquisto: dict
    utente_corrente: Optional[Any]
    operatore_username: Optional[str]
    assegnatario_username: Optional[str]
    hitl_approved: Optional[bool]
    dual_approved: Optional[bool]
    traccia_blackboard: Optional[bool]