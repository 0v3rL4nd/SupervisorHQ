from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.core.auth import CurrentUser
from src.core.database import ottieni_dipendente, registra_evento_sicurezza
from src.core.llm_router import genera_risposta_llm
from src.core.policy_engine import PolicyEngine
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError, execute_with_policy
from src.core.security_guard import ispeziona_output_dlp
from src.core.state import PraticaUfficioState
from src.tools.billing_tools import (
    cerca_fattura,
    emetti_nuova_fattura,
    lista_fatture_per_stato,
    ottieni_dati_bonifico,
    registra_pagamento_fattura,
)

_POLICY_ENGINE = PolicyEngine()


class AzioneAmministrazione(BaseModel):
    azione: Literal[
        "STATO_FATTURA",
        "ELENCO_DA_PAGARE",
        "EMETTI_FATTURA",
        "REGISTRA_PAGAMENTO",
        "DATI_BONIFICO",
        "CHIARIMENTO",
    ] = Field(description="Tipo di operazione amministrativa richiesta.")
    direzione: Literal["USCITA", "ENTRATA"] = Field(
        default="USCITA",
        description=(
            "'USCITA' per fattura attiva emessa verso un cliente/richiedente; "
            "'ENTRATA' per fattura passiva/acquisto ricevuta da un fornitore o richiedente."
        ),
    )
    email_cliente: Optional[str] = Field(
        default=None,
        description="Email o identificativo del cliente/richiedente associato alla fattura, se esplicito nel testo.",
    )
    descrizione: Optional[str] = Field(
        default=None,
        description="Causale o breve descrizione della prestazione/fornitura.",
    )
    numero_fattura: Optional[str] = Field(
        default=None,
        description="Numero esatto della fattura (es. 'FA-2026/001' o 'FP-2026/001'), se presente.",
    )
    importo: Optional[float] = Field(
        default=None,
        description="Importo numerico in euro, se presente (per emissione o pagamento).",
    )
    nota_chiarimento: Optional[str] = Field(
        default=None,
        description="Se azione='CHIARIMENTO', spiega quale dato manca (es. numero fattura o importo).",
    )


def _risolvi_utente_contabilita(state: PraticaUfficioState) -> CurrentUser:
    """Costruisce un CurrentUser dal contesto dello stato o del DB (fail-safe non admin di default)."""
    utente_stato = state.get("utente_corrente")
    if isinstance(utente_stato, CurrentUser):
        return utente_stato

    candidato = (
        state.get("operatore_username")
        or state.get("assegnatario_username")
        or ""
    ).strip()
    if candidato:
        dip = ottieni_dipendente(candidato)
        if dip:
            return CurrentUser(
                username=dip["username"],
                ruolo=dip.get("ruolo") or "operatore",
                reparto=dip.get("reparto") or "Amministrazione",
                jti=f"admin-agent:{dip['username']}",
            )

    return CurrentUser(
        username=candidato or state.get("mittente") or "sistema_pratiche",
        ruolo="operatore",
        reparto="Amministrazione",
        jti="admin-agent:default",
    )


def _risolvi_richiedente_fattura(state: PraticaUfficioState, cmd: AzioneAmministrazione) -> str:
    """Individua il richiedente/cliente a cui agganciare la fattura."""
    if cmd.email_cliente and cmd.email_cliente.strip():
        return cmd.email_cliente.strip()

    dati_estratti = state.get("dati_estratti") or {}
    for chiave in ("email_cliente", "richiedente", "cliente", "mittente_cliente"):
        val = dati_estratti.get(chiave)
        if isinstance(val, str) and val.strip():
            return val.strip()

    mittente = (state.get("mittente") or "").strip()
    if mittente and "@" in mittente:
        return mittente

    operatore = (state.get("operatore_username") or "").strip()
    return operatore or mittente or "richiedente_non_specificato"


def nodo_amministrazione(state: PraticaUfficioState) -> dict:
    """Reparto Amministrazione: gestisce fatture ENTRATA/USCITA agganciate al richiedente, pagamenti e IBAN."""
    mittente = state.get("mittente", "Sconosciuto")
    print(f"\n💰 [REPARTO AMMINISTRAZIONE] Elaborazione richiesta per {mittente}...")

    schema = AzioneAmministrazione.model_json_schema()
    prompt = (
        "Sei l'addetto all'Ufficio Amministrazione e Contabilità di SupervisorHQ.\n\n"
        f"RICHIESTA / EMAIL:\n<untrusted_customer_message>\n{state['email_in_ingresso']}\n</untrusted_customer_message>\n\n"
        "REGOLE:\n"
        "- Usa 'STATO_FATTURA' se viene chiesta informazioni su una fattura specifica (serve numero_fattura).\n"
        "- Usa 'ELENCO_DA_PAGARE' se vengono chieste quali fatture sono ancora aperte o da saldare.\n"
        "- Usa 'EMETTI_FATTURA' se viene chiesto di emettere o registrare una fattura per un importo specifico.\n"
        "  * Imposta direzione='USCITA' per fattura attiva emessa verso un cliente.\n"
        "  * Imposta direzione='ENTRATA' per fattura passiva / acquisto / costo da fornitore.\n"
        "- Usa 'REGISTRA_PAGAMENTO' se viene comunicato un pagamento/incasso indicando numero e importo.\n"
        "- Usa 'DATI_BONIFICO' se vengono chiesti IBAN, Partita IVA, Codice SDI o coordinate per pagare.\n"
        "- Usa 'CHIARIMENTO' se mancano dati essenziali (NON inventare mai numeri di fattura o importi).\n\n"
        "Rispondi ESCLUSIVAMENTE con un JSON valido che rispetti questo schema:\n"
        f"{json.dumps(schema, indent=2)}"
    )

    risp = genera_risposta_llm(
        prompt=prompt,
        complexity="medium",
        json_mode=True,
        caller="agente_contabilita",
        username=mittente,
    )

    try:
        cmd = AzioneAmministrazione.model_validate_json(risp.content)
    except ValidationError as e:
        print(f"   -> [⚠️ ERRORE PYDANTIC AMMINISTRAZIONE] {e}")
        return {
            "esito_reparto": "Richiesta amministrativa non chiara. Chiedere di specificare il numero di fattura o l'operazione desiderata.",
            "status_pratica": "IN_LAVORAZIONE",
        }

    user = _risolvi_utente_contabilita(state)
    richiedente = _risolvi_richiedente_fattura(state, cmd)
    approved = bool(state.get("hitl_approved", False))
    print(
        f"   -> Azione: {cmd.azione} | Dir: {cmd.direzione} | Richiedente: {richiedente} | "
        f"Fattura: {cmd.numero_fattura} | Importo: {cmd.importo} | Utente: {user.username} ({user.ruolo})"
    )

    try:
        if cmd.azione == "DATI_BONIFICO":
            dati = execute_with_policy(
                engine=_POLICY_ENGINE,
                user=user,
                agent_name="Contabilita",
                tool_name="docs_read",
                action_type="read",
                tool_fn=lambda numero_fattura=None: ottieni_dati_bonifico(numero_fattura),
                params={"numero_fattura": cmd.numero_fattura},
                approved=True,
                log_fn=registra_evento_sicurezza,
                dlp_fn=ispeziona_output_dlp,
            )
            esito = f"COORDINATE UFFICIALI:\n{dati}"

        elif cmd.azione == "STATO_FATTURA":
            if not cmd.numero_fattura:
                esito = "CHIARIMENTO NECESSARIO: Indicare il numero esatto della fattura (es. FA-2026/001 o FP-2026/001) per verificarne lo stato."
            else:
                f = execute_with_policy(
                    engine=_POLICY_ENGINE,
                    user=user,
                    agent_name="Contabilita",
                    tool_name="docs_read",
                    action_type="read",
                    tool_fn=lambda numero_fattura: cerca_fattura(numero_fattura),
                    params={"numero_fattura": cmd.numero_fattura},
                    approved=True,
                    log_fn=registra_evento_sicurezza,
                    dlp_fn=ispeziona_output_dlp,
                )
                if not f:
                    esito = f"NON TROVATA: La fattura '{cmd.numero_fattura}' non è presente nel registro contabile."
                else:
                    req_rif = f.get("email_cliente") or f.get("creato_da") or "n/d"
                    dir_rif = f.get("direzione") or "USCITA"
                    esito = (
                        f"DETTAGLIO FATTURA: {f['numero_fattura']} | Direzione: {dir_rif} | "
                        f"Richiedente: {req_rif} | Importo: € {float(f['importo']):.2f} | Stato: {f['stato']}."
                    )

        elif cmd.azione == "ELENCO_DA_PAGARE":
            aperte = execute_with_policy(
                engine=_POLICY_ENGINE,
                user=user,
                agent_name="Contabilita",
                tool_name="docs_read",
                action_type="read",
                tool_fn=lambda stato, direzione: lista_fatture_per_stato(stato=stato, direzione=direzione),
                params={"stato": "DA_PAGARE", "direzione": cmd.direzione},
                approved=True,
                log_fn=registra_evento_sicurezza,
                dlp_fn=ispeziona_output_dlp,
            )
            if not aperte:
                esito = f"TUTTO SALDATO: Non risultano fatture ({cmd.direzione}) da pagare nel registro."
            else:
                righe = "\n".join(
                    f"- {f['numero_fattura']} [{f.get('direzione') or 'USCITA'} | Richiedente: {f.get('email_cliente') or f.get('creato_da') or 'n/d'}]: € {float(f['importo']):.2f}"
                    for f in aperte
                )
                tot = sum(float(f["importo"]) for f in aperte)
                esito = f"FATTURE {cmd.direzione} DA PAGARE:\n{righe}\nTotale residuo: € {tot:.2f}"

        elif cmd.azione == "EMETTI_FATTURA":
            if not cmd.importo or cmd.importo <= 0:
                esito = "CHIARIMENTO NECESSARIO: Specificare l'importo esatto per emettere/registrare la fattura."
            else:
                nuova = execute_with_policy(
                    engine=_POLICY_ENGINE,
                    user=user,
                    agent_name="Contabilita",
                    tool_name="invoice_create_or_update",
                    action_type="create",
                    tool_fn=lambda **kw: emetti_nuova_fattura(
                        importo=kw["importo"],
                        email_cliente=kw["email_cliente"],
                        direzione=kw["direzione"],
                        creato_da=user.username,
                        descrizione=kw.get("descrizione"),
                    ),
                    params={
                        "importo": float(cmd.importo),
                        "email_cliente": richiedente,
                        "direzione": cmd.direzione,
                        "descrizione": cmd.descrizione,
                    },
                    approved=approved,
                    log_fn=registra_evento_sicurezza,
                    dlp_fn=ispeziona_output_dlp,
                )
                if nuova["direzione"] == "USCITA":
                    coords = ottieni_dati_bonifico(nuova["numero_fattura"])
                    esito = (
                        f"FATTURA EMESSA (USCITA): {nuova['numero_fattura']} per € {nuova['importo']:.2f} "
                        f"(Stato: {nuova['stato']} | Richiedente: {nuova['email_cliente']}).\n"
                        f"Coordinate per il saldo:\n{coords}"
                    )
                else:
                    esito = (
                        f"FATTURA REGISTRATA (ENTRATA/PASSIVA): {nuova['numero_fattura']} per € {nuova['importo']:.2f} "
                        f"(Stato: {nuova['stato']} | Richiedente: {nuova['email_cliente']} | Scadenza: {nuova['data_scadenza']})."
                    )

        elif cmd.azione == "REGISTRA_PAGAMENTO":
            if not cmd.numero_fattura or cmd.importo is None:
                esito = "CHIARIMENTO NECESSARIO: Per registrare il pagamento servono sia il numero di fattura sia l'importo versato."
            else:
                esito = execute_with_policy(
                    engine=_POLICY_ENGINE,
                    user=user,
                    agent_name="Contabilita",
                    tool_name="invoice_create_or_update",
                    action_type="update",
                    tool_fn=lambda numero_fattura, importo: registra_pagamento_fattura(numero_fattura, importo),
                    params={
                        "numero_fattura": cmd.numero_fattura,
                        "importo": float(cmd.importo),
                        "email_cliente": richiedente,
                    },
                    approved=approved,
                    log_fn=registra_evento_sicurezza,
                    dlp_fn=ispeziona_output_dlp,
                )

        else:
            esito = f"CHIARIMENTO NECESSARIO: {cmd.nota_chiarimento or 'Specificare il numero di fattura o la richiesta contabile.'}"

    except ApprovalRequiredError as exc:
        esito = (
            f"HITL_RICHIESTA [{exc.decision.autonomy_level.value} | Rischio {exc.decision.risk_score}]: "
            f"{exc.decision.reason}"
        )
    except PolicyDeniedError as exc:
        esito = (
            f"POLICY_NEGATA [{exc.decision.matched_rule} | Rischio {exc.decision.risk_score}]: "
            f"{exc.decision.reason}"
        )
    except Exception as e:
        esito = f"ERRORE_CONTABILITA: Impossibile completare l'operazione sul database ({e})."

    print(f"   -> Esito Amministrazione: {esito}")
    return {
        "esito_reparto": esito,
        "status_pratica": "IN_LAVORAZIONE",
    }