from pydantic import BaseModel, EmailStr


# --- AUTH, UTENTI & POLICY MATRIX ---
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


# --- PORTALE CLIENTI ---
class RichiestaPratica(BaseModel):
    mittente: EmailStr
    testo_email: str


class RispostaPratica(BaseModel):
    status: str
    reparto_lavorazione: str
    risposta_inviata: str


# --- CATALOGO & FATTURE ---
class SoluzioneRequest(BaseModel):
    titolo: str
    descrizione: str
    prezzo: str
    icona: str = "🚀"
    prompt_precompilato: str


class NuovaFatturaRequest(BaseModel):
    importo: float


class PagamentoRequest(BaseModel):
    numero_fattura: str
    importo_pagato: str


class AggiornaFatturaRequest(BaseModel):
    importo: float | None = None
    stato: str | None = None


# --- TICKET ASSISTENZA ---
class AggiornaStatoTicketRequest(BaseModel):
    stato: str


class CreaTicketAdminRequest(BaseModel):
    email_cliente: EmailStr
    problema: str
    priorita: str = "MEDIA"


class AggiornaTicketRequest(BaseModel):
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


# --- INBOX & CHAT INTERNA ---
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


# --- VERBALI & AZIONI HITL ---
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