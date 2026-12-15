from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

MAPPA_AGENTI = {
    "RIUNIONE": "AGENTE_AGENDA",
    "DOCUMENTO": "AGENTE_DOCUMENTI",
    "TICKET": "AGENTE_SUPPORTO",
    "EMAIL": "AGENTE_COMMERCIALE",
    "ACTION_ITEM": "AGENTE_OPERATIVO",
    "CATALOGO": "AGENTE_CATALOGO",
    "FATTURA": "AGENTE_CONTABILITA",
}

ESTENSIONI_CONSENTITE = {".txt", ".md", ".pdf", ".docx"}


class RiunioneEstratta(BaseModel):
    titolo: str = Field(description="Titolo della prossima riunione o call.")
    data_ora_iso: Optional[str] = Field(
        default=None,
        description="Data e ora in formato ISO YYYY-MM-DDTHH:MM:00. Null se non specificata.",
    )
    durata_minuti: int = Field(default=60, description="Durata stimata in minuti.")
    partecipanti: list[str] = Field(
        default_factory=list,
        description="Nomi o indirizzi email dei partecipanti da invitare.",
    )
    is_rischedulazione: bool = Field(
        default=False,
        description="True se il verbale chiede di spostare una riunione già esistente.",
    )


class DocumentoCitato(BaseModel):
    nome: str = Field(description="Nome del file, manuale, report o allegato citato.")
    contesto: str = Field(description="Breve nota sul perché è stato citato.")


class ActionItem(BaseModel):
    descrizione: str = Field(description="Attività operativa da svolgere.")
    responsabile: Optional[str] = Field(default=None, description="Nome o email dell'assegnatario.")
    scadenza: Optional[str] = Field(default=None, description="Eventuale data di scadenza.")
    richiede_ticket: bool = Field(
        default=False,
        description="True se l'attività riguarda un bug, guasto o problema tecnico da tracciare come ticket.",
    )
    email_cliente: Optional[str] = Field(
        default=None,
        description="Se richiede_ticket=True, email del CLIENTE richiedente (MAI l'email dell'operatore interno; null se assente).",
    )
    richiede_email: bool = Field(
        default=False,
        description="True se l'attività prevede di inviare un'email o un documento via email a un cliente o collega.",
    )
    destinatario_email: Optional[str] = Field(
        default=None,
        description="Indirizzo email (o nome se l'email non è nel testo) del destinatario.",
    )
    oggetto_email: Optional[str] = Field(
        default=None,
        description="Oggetto professionale dell'email da inviare.",
    )
    corpo_email: Optional[str] = Field(
        default=None,
        description="Testo pronto e professionale dell'email da inviare.",
    )
    allegato_richiesto: Optional[str] = Field(
        default=None,
        description="Nome del file locale da allegare all'email (es. 'listino_2026.pdf'), se il verbale chiede di inviarlo.",
    )
    includi_contenuto_file: Optional[str] = Field(
        default=None,
        description="Nome del file locale da leggere per includere dati o un estratto nel corpo dell'email.",
    )
    priorita_ticket: Optional[str] = Field(
        default="MEDIA",
        description="Se richiede_ticket=True, indica la priorità tra BASSA, MEDIA, ALTA, CRITICA.",
    )


class OperazioneCatalogo(BaseModel):
    azione: Literal["CREA", "AGGIORNA", "ELIMINA"] = Field(
        description="Usa 'CREA' per aggiungere una nuova soluzione, 'AGGIORNA' per modificarne una esistente, 'ELIMINA' per rimuoverla."
    )
    soluzione_id: Optional[int] = Field(
        default=None,
        description="Lascia SEMPRE null se azione='CREA'. Inserisci l'ID esistente solo per 'AGGIORNA' o 'ELIMINA'.",
    )
    titolo: Optional[str] = Field(
        default=None,
        description="Nome/titolo della soluzione (es. 'Audit Sicurezza AI'). Obbligatorio per CREA e AGGIORNA.",
    )
    prezzo: Optional[str] = Field(
        default=None,
        description="Prezzo esatto indicato nel verbale (es. '€ 390 / mese'). Obbligatorio per CREA.",
    )
    descrizione: Optional[str] = Field(
        default=None,
        description="Testo descrittivo della soluzione (NON il titolo). Obbligatorio per CREA.",
    )
    icona: str = Field(default="🚀", description="Singola emoji rappresentativa (es. '🛡️').")
    prompt_precompilato: Optional[str] = Field(
        default=None,
        description="Prompt precompilato per il portale clienti.",
    )
    responsabile: Optional[str] = Field(default=None, description="Nome o username di chi deve approvare.")


class OperazioneFattura(BaseModel):
    azione: Literal["EMETTI", "PAGA", "AGGIORNA", "ELIMINA"] = Field(
        description="Tipo operazione sulla fattura."
    )
    numero_fattura: Optional[str] = Field(
        default=None,
        description="Lascia null se azione='EMETTI'. Obbligatorio per PAGA, AGGIORNA, ELIMINA.",
    )
    importo: Optional[float] = Field(default=None, description="Importo in euro (es. 1850.0).")
    stato: Optional[Literal["DA_PAGARE", "PAGATA"]] = Field(
        default=None,
        description="Stato per AGGIORNA: 'DA_PAGARE' o 'PAGATA'.",
    )
    responsabile: Optional[str] = Field(default=None, description="Nome o username di chi deve approvare.")


class AnalisiVerbale(BaseModel):
    titolo_verbale: str = Field(default="Documento senza titolo", description="Titolo sintetico.")
    riepilogo: str = Field(default="Nessun riepilogo estratto.", description="Riassunto esecutivo in 2-3 frasi.")
    riunioni: list[RiunioneEstratta] = Field(default_factory=list)
    documenti_citati: list[DocumentoCitato] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    operazioni_catalogo: list[OperazioneCatalogo] = Field(default_factory=list)
    operazioni_fatture: list[OperazioneFattura] = Field(default_factory=list)


class AzioneRigenerata(BaseModel):
    descrizione: str = Field(description="Nuova descrizione sintetica dell'azione.")
    payload: dict = Field(description="Dizionario payload aggiornato mantenendo esattamente le stesse chiavi.")