"""Facade retrocompatibile per il sottosistema Verbali & HITL."""

from src.agents.minutes.analyzer import elabora_verbale, rigenera_azione_verbale
from src.agents.minutes.executors import esegui_azione_verbale, verifica_slot_azione_verbale
from src.agents.minutes.schemas import (
    ActionItem,
    AnalisiVerbale,
    AzioneRigenerata,
    DocumentoCitato,
    ESTENSIONI_CONSENTITE,
    MAPPA_AGENTI,
    MODELLO_LLM,
    OPZIONI_LLM,
    OperazioneCatalogo,
    OperazioneFattura,
    RiunioneEstratta,
)

__all__ = [
    "MODELLO_LLM",
    "OPZIONI_LLM",
    "MAPPA_AGENTI",
    "ESTENSIONI_CONSENTITE",
    "RiunioneEstratta",
    "DocumentoCitato",
    "ActionItem",
    "OperazioneCatalogo",
    "OperazioneFattura",
    "AnalisiVerbale",
    "AzioneRigenerata",
    "elabora_verbale",
    "rigenera_azione_verbale",
    "esegui_azione_verbale",
    "verifica_slot_azione_verbale",
]