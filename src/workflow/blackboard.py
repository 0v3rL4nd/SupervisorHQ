from __future__ import annotations

import uuid
from typing import Any, Callable

from src.core.db import registra_evento_sicurezza, salva_stato_blackboard

AGENTI_REGISTRATI = {
    "AGENTE_COMMERCIALE",
    "AGENTE_SUPPORTO",
    "AGENTE_CONTABILITA",
    "AGENTE_SEGRETERIA",
    "AGENTE_SICUREZZA",
    "AGENTE_COMPLIANCE",
    "AGENTE_OPERATIVO",
}

_ALIAS_AGENTI: dict[str, str] = {
    "commerciale": "AGENTE_COMMERCIALE",
    "agente_commerciale": "AGENTE_COMMERCIALE",
    "supporto": "AGENTE_SUPPORTO",
    "assistenza tecnica": "AGENTE_SUPPORTO",
    "ticket_resolution_agent": "AGENTE_SUPPORTO",
    "agente_supporto": "AGENTE_SUPPORTO",
    "contabilita": "AGENTE_CONTABILITA",
    "contabilità": "AGENTE_CONTABILITA",
    "fatturazione": "AGENTE_CONTABILITA",
    "amministrazione": "AGENTE_CONTABILITA",
    "agente_contabilita": "AGENTE_CONTABILITA",
    "agenda": "AGENTE_SEGRETERIA",
    "segreteria": "AGENTE_SEGRETERIA",
    "agente_segreteria": "AGENTE_SEGRETERIA",
    "sicurezza": "AGENTE_SICUREZZA",
    "soc": "AGENTE_SICUREZZA",
    "agente_sicurezza": "AGENTE_SICUREZZA",
    "compliance": "AGENTE_COMPLIANCE",
    "gdpr": "AGENTE_COMPLIANCE",
    "agente_compliance": "AGENTE_COMPLIANCE",
    "minutes_agent": "AGENTE_OPERATIVO",
    "operativo": "AGENTE_OPERATIVO",
    "autonomo": "AGENTE_OPERATIVO",
    "agente_operativo": "AGENTE_OPERATIVO",
}

MAX_ITERAZIONI_BLACKBOARD = 4


def normalizza_nome_agente(nome: str | None) -> str:
    """Converte nomi di reparto o agenti legacy nei 7 agenti canonici della Blackboard."""
    raw = (nome or "").strip()
    if not raw:
        return "AGENTE_OPERATIVO"
    upper = raw.upper()
    if upper in AGENTI_REGISTRATI:
        return upper
    low = raw.lower()
    if low in _ALIAS_AGENTI:
        return _ALIAS_AGENTI[low]
    for chiave, canonico in _ALIAS_AGENTI.items():
        if chiave in low:
            return canonico
    return "AGENTE_OPERATIVO"


class BlackboardCollaborativa:
    """
    Stato condiviso per la collaborazione iterativa peer-to-peer tra agenti specialistici.
    Traccia piano operativo, contributi parziali, richieste incrociate e delegation_chain.
    """

    def __init__(
        self,
        richiedente: str,
        obiettivo_globale: str,
        task_id: str | None = None,
        canale: str = "CHAT",
    ) -> None:
        prefisso = (canale or "TASK").strip().upper()
        self.canale = prefisso
        self.task_id = task_id or f"{prefisso}-{uuid.uuid4().hex[:8].upper()}"
        self.richiedente = richiedente
        self.obiettivo_globale = obiettivo_globale
        self.piano: list[dict[str, Any]] = []
        self.contributi: dict[str, list[dict[str, Any]]] = {}
        self.coda_peer: list[dict[str, str]] = []
        self.delegation_chain: list[str] = ["SUPERVISOR"]
        self.iterazioni = 0

    def aggiungi_step(self, agente: str, sotto_obiettivo: str) -> None:
        ag = normalizza_nome_agente(agente)
        self.piano.append({
            "agente": ag,
            "obiettivo": sotto_obiettivo,
            "stato": "IN_ATTESA",
            "canale": self.canale,
        })

    def richiedi_consulto_peer(self, da_agente: str, a_agente: str, quesito: str) -> bool:
        """Permette a un agente di interpellare un collega durante l'elaborazione."""
        mittente = normalizza_nome_agente(da_agente)
        destinatario = normalizza_nome_agente(a_agente)
        if destinatario not in AGENTI_REGISTRATI or mittente == destinatario:
            return False
        if self.iterazioni >= MAX_ITERAZIONI_BLACKBOARD:
            registra_evento_sicurezza(
                modulo="MULTI_AGENT",
                livello_rischio="MEDIO",
                azione="PEER_LOOP_CAPPED",
                dettaglio=f"Raggiunto limite iterazioni ({MAX_ITERAZIONI_BLACKBOARD}) su {self.task_id}.",
                utente_o_mittente=mittente,
                contesto=self.task_id,
            )
            return False

        self.coda_peer.append({
            "da_agente": mittente,
            "a_agente": destinatario,
            "quesito": quesito.strip(),
        })
        return True

    def registra_contributo(self, agente: str, esito: str, dati: dict[str, Any] | None = None) -> None:
        ag = normalizza_nome_agente(agente)
        self.contributi.setdefault(ag, []).append({
            "iterazione": self.iterazioni,
            "esito": esito,
            "dati": dati or {},
        })
        if self.delegation_chain[-1] != ag:
            self.delegation_chain.append(ag)

    def esegui_ciclo_collaborativo(
        self,
        dispatcher_fn: Callable[[str, str, dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        """
        Esegue tutti gli step del piano iniziale e risolve iterativamente le consultazioni peer
        finché la coda non è vuota o si raggiunge MAX_ITERAZIONI_BLACKBOARD.
        """
        for step in self.piano:
            ag = step["agente"]
            res = dispatcher_fn(ag, step["obiettivo"], self.snapshot())
            self.registra_contributo(ag, res.get("risposta", ""), res.get("dati"))
            step["stato"] = "COMPLETATO"

            peer = res.get("consulto_peer")
            if peer and peer.get("a_agente") and peer.get("quesito"):
                self.richiedi_consulto_peer(ag, peer["a_agente"], peer["quesito"])

        while self.coda_peer and self.iterazioni < MAX_ITERAZIONI_BLACKBOARD:
            self.iterazioni += 1
            richiesta = self.coda_peer.pop(0)
            target = richiesta["a_agente"]
            quesito_contestualizzato = (
                f"[CONSULTO PEER DA {richiesta['da_agente']}]: {richiesta['quesito']}\n"
                f"Contesto richiesta originale: {self.obiettivo_globale}"
            )
            res = dispatcher_fn(target, quesito_contestualizzato, self.snapshot())
            self.registra_contributo(target, res.get("risposta", ""), res.get("dati"))

            peer_successivo = res.get("consulto_peer")
            if peer_successivo and peer_successivo.get("a_agente") and peer_successivo.get("quesito"):
                self.richiedi_consulto_peer(target, peer_successivo["a_agente"], peer_successivo["quesito"])

        salva_stato_blackboard(
            task_id=self.task_id,
            richiedente=self.richiedente,
            stato="COMPLETATO",
            piano=self.piano,
            contributi=self.contributi,
            delegation_chain=self.delegation_chain,
            iterazioni=self.iterazioni,
            obiettivo_globale=self.obiettivo_globale,
        )
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "canale": self.canale,
            "obiettivo_globale": self.obiettivo_globale,
            "delegation_chain": list(self.delegation_chain),
            "iterazioni": self.iterazioni,
            "contributi": self.contributi,
        }


def registra_flusso_su_blackboard(
    *,
    canale: str,
    richiedente: str,
    obiettivo: str,
    passaggi: list[dict[str, Any]],
    iterazioni_peer: int = 0,
) -> dict[str, Any]:
    """
    Registra nella Blackboard qualsiasi flusso operativo (Ticket AI, Portale Clienti,
    Inbox Gmail, Verbali HITL, Fatturazione) rendendo uniforme la visibilità delle catene di lavoro.
    """
    bb = BlackboardCollaborativa(
        richiedente=richiedente,
        obiettivo_globale=obiettivo,
        canale=canale,
    )
    bb.iterazioni = max(0, int(iterazioni_peer))

    for idx, p in enumerate(passaggi):
        ag = normalizza_nome_agente(p.get("agente"))
        sub_obj = str(p.get("obiettivo") or obiettivo)
        esito = str(p.get("esito") or "")
        dati = p.get("dati") if isinstance(p.get("dati"), dict) else {}

        bb.piano.append({
            "agente": ag,
            "obiettivo": sub_obj,
            "stato": "COMPLETATO",
            "canale": bb.canale,
            "step": idx + 1,
        })
        bb.registra_contributo(ag, esito, dati)

    salva_stato_blackboard(
        task_id=bb.task_id,
        richiedente=bb.richiedente,
        stato="COMPLETATO",
        piano=bb.piano,
        contributi=bb.contributi,
        delegation_chain=bb.delegation_chain,
        iterazioni=bb.iterazioni,
        obiettivo_globale=bb.obiettivo_globale,
    )
    return bb.snapshot()