"""Centralized Pydantic request and response schemas for all FastAPI routers."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr


# --- AUTH, USERS & POLICY MATRIX ---
class LoginRequest(BaseModel):
    username: str
    password: str


class AggiornaAssegnazioniRequest(BaseModel):
    assegnazioni: list[dict[str, str]]


class CreaDipendenteRequest(BaseModel):
    username: str
    password: str
    nome_completo: str
    ruolo: str = "operatore"
    reparto: str = "Generale"


class AggiornaPolicyRuleRequest(BaseModel):
    allowed_roles: list[str]
    allowed_agents: list[str]
    allowed_departments: list[str] | None = None
    base_autonomy: str
    max_auto_amount: float | None = None


# --- CUSTOMER PORTAL ---
class RichiestaPratica(BaseModel):
    mittente: EmailStr
    testo_email: str


class PortalOtpRequest(BaseModel):
    email: EmailStr


class PortalOtpVerifyRequest(BaseModel):
    email: EmailStr
    code: str


class RispostaPratica(BaseModel):
    status: str
    reparto_lavorazione: str
    risposta_inviata: str


# --- CATALOG & BILLING ---
class SoluzioneRequest(BaseModel):
    titolo: str
    descrizione: str
    prezzo: str
    icona: str = "🚀"
    prompt_precompilato: str


class NuovaFatturaRequest(BaseModel):
    importo: float
    direzione: str = "ATTIVA"
    email_cliente: str | None = None
    descrizione: str | None = None


class PagamentoRequest(BaseModel):
    numero_fattura: str
    importo_pagato: str


class AggiornaFatturaRequest(BaseModel):
    importo: float | None = None
    stato: str | None = None
    direzione: str | None = None
    email_cliente: str | None = None
    descrizione: str | None = None


# --- SUPPORT TICKETS ---
class AggiornaStatoTicketRequest(BaseModel):
    stato: str


class CreaTicketAdminRequest(BaseModel):
    email_cliente: EmailStr
    problema: str
    priorita: str = "MEDIA"


class AggiornaTicketRequest(BaseModel):
    email_cliente: EmailStr | None = None
    problema: str | None = None
    priorita: str | None = None
    stato: str | None = None


class RigeneraTicketRequest(BaseModel):
    istruzioni_utente: str
    bozza_corrente: dict


class CommittaRisoluzioneTicketRequest(BaseModel):
    oggetto_email: str
    risposta_cliente: str
    nuovo_stato: str = "CHIUSO"
    invia_email_cliente: bool = True
    email_destinatario: EmailStr | None = None


# --- INBOX, INTERNAL CHAT & CRM ---
class ApprovaEmailInboxRequest(BaseModel):
    mittente: str
    oggetto: str = ""
    testo_email: str
    risposta_modificata: str | None = None


class RigeneraEmailInboxRequest(BaseModel):
    mittente: str
    oggetto: str = ""
    testo_email: str
    istruzioni_utente: str


class ChatInternaRequest(BaseModel):
    domanda: str


class RichiestaCollaborativa(BaseModel):
    domanda: str
    session_id: str = "default"


class AggiornaCrmRequest(BaseModel):
    email_cliente: str
    ragione_sociale: str | None = None
    tier_cliente: str = "STANDARD"
    nota_aggiuntiva: str | None = None


# --- MEETING MINUTES & HITL ACTIONS ---
class VerbaleTestoRequest(BaseModel):
    testo: str


class AggiornaAzioneVerbaleRequest(BaseModel):
    descrizione: str | None = None
    payload: dict | None = None


class RigeneraAzioneVerbaleRequest(BaseModel):
    istruzioni_utente: str
    payload: dict | None = None


class ApprovaAzioneVerbaleRequest(BaseModel):
    conferma_critica: bool = False
    motivo_conferma: str | None = None


# --- CONFIG-AS-CODE ---
class ConfigImportRequest(BaseModel):
    content: str
    format: str = "auto"
    target_section: str | None = None
    conferma_critica: bool = False
    motivo_conferma: str | None = None


class ConfigRemoteSyncRequest(BaseModel):
    url: str
    format: str = "auto"
    target_section: str | None = None
    conferma_critica: bool = False
    motivo_conferma: str | None = None


class ConfigRollbackRequest(BaseModel):
    conferma_critica: bool = False
    motivo_conferma: str | None = None
