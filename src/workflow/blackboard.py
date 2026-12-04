from __future__ import annotations

import uuid
from typing import Any, Callable

from src.core.database import registra_evento_sicurezza
from src.core.db.memory_repo import salva_stato_blackboard

AGENTI_REGISTRATI = {
    "AGENTE_COMMERCIALE",
    "AGENTE_SUPPORTO",
    "AGENTE_CONTABILITA",
    "AGENTE_SEGRETERIA",
    "AGENTE_SICUREZZA",
    "AGENTE_COMPLIANCE",
    "AGENTE_OPERATIVO",
}

MAX_ITERAZIONI_BLACKBOARD = 4


class BlackboardCollaborativa:
    """
    Stato condiviso per la collaborazione iterativa peer-to-peer tra agenti specialistici.
    Traccia piano operativo, contributi parziali, richieste incrociate e delegation_chain.
    """

    def __init__(self, richiedente: str, obiettivo_globale: str, task_id: str | None = None) -> None:
        self.task_id = task_id or f"TASK-{uuid.uuid4().hex[:10].upper()}"
        self.richiedente = richiedente
        self.obiettivo_globale = obiettivo_globale
        self.piano: list[dict[str, Any]] = []
        self.contributi: dict[str, list[dict[str, Any]]] = {}
        self.coda_peer: list[dict[str, str]] = []
        self.delegation_chain: list[str] = ["SUPERVISOR"]
        self.iterazioni = 0

    def aggiungi_step(self, agente: str, sotto_obiettivo: str) -> None:
        ag = agente.strip().upper()
        if ag not in AGENTI_REGISTRATI:
            raise ValueError(f"Agente non riconosciuto nella Blackboard: {ag}")
        self.piano.append({"agente": ag, "obiettivo": sotto_obiettivo, "stato": "IN_ATTESA"})

    def richiedi_consulto_peer(self, da_agente: str, a_agente: str, quesito: str) -> bool:
        """Permette a un agente di interpellare un collega durante l'elaborazione."""
        mittente = da_agente.strip().upper()
        destinatario = a_agente.strip().upper()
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
        ag = agente.strip().upper()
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
        `dispatcher_fn(agente, prompt_task, contesto_blackboard)` ritorna:
        {"risposta": str, "dati": dict, "consulto_peer": {"a_agente": str, "quesito": str} | None}
        """
        # 1. Esecuzione step iniziali del piano
        for step in self.piano:
            ag = step["agente"]
            res = dispatcher_fn(ag, step["obiettivo"], self.snapshot())
            self.registra_contributo(ag, res.get("risposta", ""), res.get("dati"))
            step["stato"] = "COMPLETATO"

            peer = res.get("consulto_peer")
            if peer and peer.get("a_agente") and peer.get("quesito"):
                self.richiedi_consulto_peer(ag, peer["a_agente"], peer["quesito"])

        # 2. Loop iterativo peer-to-peer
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
        )
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "obiettivo_globale": self.obiettivo_globale,
            "delegation_chain": list(self.delegation_chain),
            "iterazioni": self.iterazioni,
            "contributi": self.contributi,
        }