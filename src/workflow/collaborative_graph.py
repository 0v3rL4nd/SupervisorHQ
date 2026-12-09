from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from src.core.auth import CurrentUser


class ContributoAgente(TypedDict):
    agente: str
    stato: Literal["completato", "bloccato", "errore"]
    sintesi: str
    dati: dict[str, Any]


class StatoCollaborativo(TypedDict):
    richiesta: str
    utente: CurrentUser
    piano_agenti: list[str]
    indice_step: int
    contributi: Annotated[list[ContributoAgente], operator.add]
    risposta_finale: str
    bloccata_sicurezza: bool