from __future__ import annotations

import operator
from typing import Annotated, Any, Callable, Literal, Optional, TypedDict

import ollama
from langgraph.graph import END, START, StateGraph

from src.core.auth import CurrentUser
from src.core.policy_pep import PolicyDeniedError
from src.core.security_guard import analizza_sicurezza_testo, ispeziona_output_dlp
from src.tools.kb_tools import tool_kb_search_rbac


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