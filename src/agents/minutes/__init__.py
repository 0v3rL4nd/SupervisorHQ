"""Modular meeting minutes package: analysis, HITL regeneration, and policy-enforced execution."""

from src.agents.minutes.analyzer import elabora_verbale, rigenera_azione_verbale
from src.agents.minutes.executors import esegui_azione_verbale, verifica_slot_azione_verbale
from src.agents.minutes.schemas import (
    ESTENSIONI_CONSENTITE,
    MAPPA_AGENTI,
    ActionItem,
    AnalisiVerbale,
    AzioneRigenerata,
    DocumentoCitato,
    OperazioneCatalogo,
    OperazioneFattura,
    RiunioneEstratta,
)

__all__ = [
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