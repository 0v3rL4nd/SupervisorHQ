from __future__ import annotations

import json
from typing import Literal, Optional

import ollama
from pydantic import BaseModel, Field, ValidationError

from src.core.auth import CurrentUser
from src.core.database import ottieni_dipendente, registra_evento_sicurezza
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

MODELLO_LLM = "qwen2.5:14b"
OPZIONI_LLM = {"num_ctx": 8192, "temperature": 0.1}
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
    numero_fattura: Optional[str] = Field(
        default=None,
        description="Numero esatto della fattura (es. 'F-2026/001'), se presente nell'email.",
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


def nodo_amministrazione(state: PraticaUfficioState) -> dict:
    """Reparto Amministrazione: verifica fatture, registra pagamenti, emette documenti e fornisce IBAN."""
    mittente = state.get("mittente", "Sconosciuto")
    print(f"\n💰 [REPARTO AMMINISTRAZIONE] Elaborazione richiesta per {mittente}...")

    schema = AzioneAmministrazione.model_json_schema()
    prompt = (
        "Sei l'addetto all'Ufficio Amministrazione e Contabilità di SupervisorHQ.\n\n"
        f"EMAIL DEL CLIENTE:\n<untrusted_customer_message>\n{state['email_in_ingresso']}\n</untrusted_customer_message>\n\n"
        "REGOLE:\n"
        "- Usa 'STATO_FATTURA' se il cliente chiede informazioni su una fattura specifica (serve numero_fattura).\n"
        "- Usa 'ELENCO_DA_PAGARE' se chiede quali fatture sono ancora aperte o da saldare.\n"
        "- Usa 'EMETTI_FATTURA' se chiede di emettere una nuova fattura per un importo specifico.\n"
        "- Usa 'REGISTRA_PAGAMENTO' se comunica di aver pagato una fattura indicando numero e importo.\n"
        "- Usa 'DATI_BONIFICO' se chiede IBAN, Partita IVA, Codice SDI o coordinate per pagare.\n"
        "- Usa 'CHIARIMENTO' se mancano dati essenziali (NON inventare mai numeri di fattura o importi).\n\n"
        "Rispondi ESCLUSIVAMENTE con un JSON valido che rispetti questo schema:\n"
        f"{json.dumps(schema, indent=2)}"
    )

    risp = ollama.chat(
        model=MODELLO_LLM,
        messages=[{"role": "user", "content": prompt}],
        format="json",
        options=OPZIONI_LLM,
    )

    try:
        cmd = AzioneAmministrazione.model_validate_json(risp["message"]["content"].strip())
    except ValidationError as e:
        print(f"   -> [⚠️ ERRORE PYDANTIC AMMINISTRAZIONE] {e}")
        return {
            "esito_reparto": "Richiesta amministrativa non chiara. Chiedere al cliente di specificare il numero di fattura o l'operazione desiderata.",
            "status_pratica": "IN_LAVORAZIONE",
        }

    user = _risolvi_utente_contabilita(state)
    approved = bool(state.get("hitl_approved", False))
    print(f"   -> Azione: {cmd.azione} | Fattura: {cmd.numero_fattura} | Importo: {cmd.importo} | Utente: {user.username} ({user.ruolo})")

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
                esito = "CHIARIMENTO NECESSARIO: Indicare il numero esatto della fattura (es. F-2026/001) per verificarne lo stato."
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
                    esito = f"DETTAGLIO FATTURA: {f['numero_fattura']} | Importo: € {float(f['importo']):.2f} | Stato: {f['stato']}."

        elif cmd.azione == "ELENCO_DA_PAGARE":
            aperte = execute_with_policy(
                engine=_POLICY_ENGINE,
                user=user,
                agent_name="Contabilita",
                tool_name="docs_read",
                action_type="read",
                tool_fn=lambda stato: lista_fatture_per_stato(stato),
                params={"stato": "DA_PAGARE"},
                approved=True,
                log_fn=registra_evento_sicurezza,
                dlp_fn=ispeziona_output_dlp,
            )
            if not aperte:
                esito = "TUTTO SALDATO: Non risultano fatture da pagare nel registro."
            else:
                righe = "\n".join(f"- {f['numero_fattura']}: € {float(f['importo']):.2f}" for f in aperte)
                tot = sum(float(f["importo"]) for f in aperte)
                esito = f"FATTURE DA PAGARE:\n{righe}\nTotale residuo: € {tot:.2f}"

        elif cmd.azione == "EMETTI_FATTURA":
            if not cmd.importo or cmd.importo <= 0:
                esito = "CHIARIMENTO NECESSARIO: Specificare l'importo esatto per emettere la fattura."
            else:
                nuova = execute_with_policy(
                    engine=_POLICY_ENGINE,
                    user=user,
                    agent_name="Contabilita",
                    tool_name="invoice_create_or_update",
                    action_type="create",
                    tool_fn=lambda importo: emetti_nuova_fattura(importo),
                    params={"importo": float(cmd.importo)},
                    approved=approved,
                    log_fn=registra_evento_sicurezza,
                    dlp_fn=ispeziona_output_dlp,
                )
                coords = ottieni_dati_bonifico(nuova["numero_fattura"])
                esito = (
                    f"FATTURA EMESSA: {nuova['numero_fattura']} per € {nuova['importo']:.2f} (Stato: {nuova['stato']}).\n"
                    f"Coordinate per il saldo:\n{coords}"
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
                    params={"numero_fattura": cmd.numero_fattura, "importo": float(cmd.importo)},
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