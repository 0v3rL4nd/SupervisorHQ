from __future__ import annotations

import json
import logging
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.agents.common import (
    POLICY_ENGINE,
    call_structured_llm,
    format_policy_error,
    resolve_state_user,
)
from src.core.auth import CurrentUser
from src.core.db import registra_evento_sicurezza
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError, execute_with_policy
from src.core.security import ispeziona_output_dlp
from src.core.state import PraticaUfficioState
from src.tools.billing_tools import (
    cerca_fattura,
    emetti_nuova_fattura,
    lista_fatture_per_stato,
    ottieni_dati_bonifico,
    registra_pagamento_fattura,
)

logger = logging.getLogger(__name__)


class AzioneAmministrazione(BaseModel):
    azione: Literal[
        "STATO_FATTURA",
        "ELENCO_DA_PAGARE",
        "EMETTI_FATTURA",
        "REGISTRA_PAGAMENTO",
        "DATI_BONIFICO",
        "CHIARIMENTO",
    ] = Field(description="Tipo di operazione amministrativa richiesta.")
    direzione: Literal["ATTIVA", "PASSIVA"] = Field(
        default="ATTIVA",
        description=(
            "'ATTIVA' per fattura attiva / ricavo / entrata di cassa emessa verso un cliente; "
            "'PASSIVA' per fattura passiva / costo / uscita di cassa ricevuta da un fornitore."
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


def _resolve_invoice_requester(state: PraticaUfficioState, cmd: AzioneAmministrazione) -> str:
    """Identify the customer or internal requester associated with an invoice."""
    if cmd.email_cliente and cmd.email_cliente.strip():
        return cmd.email_cliente.strip()

    dati_estratti = state.get("dati_estratti") or {}
    for key in ("email_cliente", "richiedente", "cliente", "mittente_cliente"):
        val = dati_estratti.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()

    mittente = (state.get("mittente") or "").strip()
    if mittente and "@" in mittente:
        return mittente

    operatore = (state.get("operatore_username") or "").strip()
    return operatore or mittente or "richiedente_non_specificato"


def _dispatch_billing_action(
    cmd: AzioneAmministrazione,
    *,
    user: CurrentUser,
    requester: str,
    approved: bool,
    dual_approved: bool,
) -> str:
    """Execute the validated accounting action through Policy PEP."""
    if cmd.azione == "DATI_BONIFICO":
        dati = execute_with_policy(
            engine=POLICY_ENGINE,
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
        return f"COORDINATE UFFICIALI:\n{dati}"

    if cmd.azione == "STATO_FATTURA":
        if not cmd.numero_fattura:
            return "CHIARIMENTO NECESSARIO: Indicare il numero esatto della fattura (es. FA-2026/001 o FP-2026/001) per verificarne lo stato."
        inv = execute_with_policy(
            engine=POLICY_ENGINE,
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
        if not inv:
            return f"NON TROVATA: La fattura '{cmd.numero_fattura}' non è presente nel registro contabile."
        req_rif = inv.get("email_cliente") or inv.get("creato_da") or "n/d"
        dir_rif = inv.get("direzione") or "ATTIVA"
        etichetta = "ATTIVA (Entrata +)" if dir_rif == "ATTIVA" else "PASSIVA (Uscita -)"
        return (
            f"DETTAGLIO FATTURA: {inv['numero_fattura']} | Tipo: {etichetta} | "
            f"Controparte: {req_rif} | Importo: € {float(inv['importo']):.2f} | Stato: {inv['stato']}."
        )

    if cmd.azione == "ELENCO_DA_PAGARE":
        aperte = execute_with_policy(
            engine=POLICY_ENGINE,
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
            return f"TUTTO SALDATO: Non risultano fatture ({cmd.direzione}) aperte nel registro."
        righe = "\n".join(
            f"- {f['numero_fattura']} [{f.get('direzione') or 'ATTIVA'} | Controparte: {f.get('email_cliente') or f.get('creato_da') or 'n/d'}]: € {float(f['importo']):.2f}"
            for f in aperte
        )
        tot = sum(float(f["importo"]) for f in aperte)
        return f"FATTURE {cmd.direzione} APERTE:\n{righe}\nTotale residuo: € {tot:.2f}"

    if cmd.azione == "EMETTI_FATTURA":
        if not cmd.importo or cmd.importo <= 0:
            return "CHIARIMENTO NECESSARIO: Specificare l'importo esatto per emettere/registrare la fattura."
        nuova = execute_with_policy(
            engine=POLICY_ENGINE,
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
                "email_cliente": requester,
                "direzione": cmd.direzione,
                "descrizione": cmd.descrizione,
            },
            approved=approved,
            dual_approved=dual_approved,
            log_fn=registra_evento_sicurezza,
            dlp_fn=ispeziona_output_dlp,
        )
        if nuova["direzione"] == "ATTIVA":
            coords = ottieni_dati_bonifico(nuova["numero_fattura"])
            return (
                f"FATTURA ATTIVA EMESSA (Entrata +): {nuova['numero_fattura']} per € {nuova['importo']:.2f} "
                f"(Stato: {nuova['stato']} | Cliente: {nuova['email_cliente']}).\n"
                f"Coordinate per il saldo:\n{coords}"
            )
        return (
            f"FATTURA PASSIVA REGISTRATA (Uscita -): {nuova['numero_fattura']} per € {nuova['importo']:.2f} "
            f"(Stato: {nuova['stato']} | Fornitore: {nuova['email_cliente']} | Scadenza: {nuova['data_scadenza']})."
        )

    if cmd.azione == "REGISTRA_PAGAMENTO":
        if not cmd.numero_fattura or cmd.importo is None:
            return "CHIARIMENTO NECESSARIO: Per registrare il pagamento servono sia il numero di fattura sia l'importo versato."
        return execute_with_policy(
            engine=POLICY_ENGINE,
            user=user,
            agent_name="Contabilita",
            tool_name="invoice_create_or_update",
            action_type="update",
            tool_fn=lambda numero_fattura, importo, **_kw: registra_pagamento_fattura(numero_fattura, importo),
            params={
                "numero_fattura": cmd.numero_fattura,
                "importo": float(cmd.importo),
                "email_cliente": requester,
            },
            approved=approved,
            dual_approved=dual_approved,
            log_fn=registra_evento_sicurezza,
            dlp_fn=ispeziona_output_dlp,
        )

    return f"CHIARIMENTO NECESSARIO: {cmd.nota_chiarimento or 'Specificare il numero di fattura o la richiesta contabile.'}"


def nodo_amministrazione(state: PraticaUfficioState) -> dict:
    """Accounting department node: handles active/passive invoices, payments, and bank details."""
    mittente = state.get("mittente", "Sconosciuto")
    logger.info("Billing node processing request for %s", mittente)

    schema = AzioneAmministrazione.model_json_schema()
    prompt = (
        "Sei l'addetto all'Ufficio Amministrazione e Contabilità di SupervisorHQ.\n\n"
        f"RICHIESTA / EMAIL:\n<untrusted_customer_message>\n{state['email_in_ingresso']}\n</untrusted_customer_message>\n\n"
        "REGOLE:\n"
        "- Usa 'STATO_FATTURA' se viene chiesta informazioni su una fattura specifica (serve numero_fattura).\n"
        "- Usa 'ELENCO_DA_PAGARE' se vengono chieste quali fatture sono ancora aperte o da saldare.\n"
        "- Usa 'EMETTI_FATTURA' se viene chiesto di emettere o registrare una fattura per un importo specifico.\n"
        "  * Imposta direzione='ATTIVA' per fattura attiva / ricavo / entrata di cassa verso un cliente.\n"
        "  * Imposta direzione='PASSIVA' per fattura passiva / spesa / uscita di cassa da fornitore.\n"
        "- Usa 'REGISTRA_PAGAMENTO' se viene comunicato un pagamento/incasso indicando numero e importo.\n"
        "- Usa 'DATI_BONIFICO' se vengono chiesti IBAN, Partita IVA, Codice SDI o coordinate per pagare.\n"
        "- Usa 'CHIARIMENTO' se mancano dati essenziali (NON inventare mai numeri di fattura o importi).\n\n"
        "Rispondi ESCLUSIVAMENTE con un JSON valido che rispetti questo schema:\n"
        f"{json.dumps(schema, indent=2)}"
    )

    try:
        cmd = call_structured_llm(
            prompt=prompt,
            schema_cls=AzioneAmministrazione,
            complexity="medium",
            caller="agente_contabilita",
            username=mittente,
        )
    except ValidationError as exc:
        logger.warning("Billing Pydantic validation error: %s", exc)
        return {
            "esito_reparto": "Richiesta amministrativa non chiara. Chiedere di specificare il numero di fattura o l'operazione desiderata.",
            "status_pratica": "IN_LAVORAZIONE",
        }

    user = resolve_state_user(state, default_department="Amministrazione", jti_prefix="billing-agent")
    requester = _resolve_invoice_requester(state, cmd)
    approved = bool(state.get("hitl_approved", False))
    dual_approved = bool(state.get("dual_approved", False))
    logger.info(
        "Billing action=%s dir=%s requester=%s invoice=%s amount=%s user=%s(%s)",
        cmd.azione,
        cmd.direzione,
        requester,
        cmd.numero_fattura,
        cmd.importo,
        user.username,
        user.ruolo,
    )

    try:
        esito = _dispatch_billing_action(
            cmd,
            user=user,
            requester=requester,
            approved=approved,
            dual_approved=dual_approved,
        )
    except (ApprovalRequiredError, PolicyDeniedError) as exc:
        esito = format_policy_error(exc)
    except Exception as exc:
        esito = f"ERRORE_CONTABILITA: Impossibile completare l'operazione sul database ({exc})."

    return {
        "esito_reparto": esito,
        "status_pratica": "IN_LAVORAZIONE",
    }