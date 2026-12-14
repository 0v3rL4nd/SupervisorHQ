"""RBAC Knowledge Base search, indexing, and deletion tools governed by PolicyEngine + PEP + DLP."""

from __future__ import annotations

import sqlite3
from typing import Any, Callable, Iterable, Optional

from pydantic import BaseModel

from src.core.auth import CurrentUser
from src.core.db import get_connection, registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyDecision, PolicyEngine, PolicyRequest
from src.core.policy_pep import ApprovalRequiredError, enforce_policy
from src.core.rbac_rag import (
    RagChunkResult,
    RagIngestResult,
    estrai_citazioni_rag,
    formatta_contesto_rag_sicuro,
    indicizza_documento_rbac,
    init_rag_tables,
    recupera_contesto_rbac,
)
from src.core.security import ispeziona_output_dlp
from src.tools._policy import TOOL_POLICY_ENGINE


class KbSearchOutput(BaseModel):
    allowed: bool
    autonomy_level: AutonomyLevel
    query: str
    chunks: list[RagChunkResult]
    formatted_context: str
    citations: list[dict[str, Any]] = []
    dlp_violations: list[str] = []


class KbIndexOutput(BaseModel):
    allowed: bool
    autonomy_level: AutonomyLevel
    result: RagIngestResult


class KbDeleteOutput(BaseModel):
    allowed: bool
    autonomy_level: AutonomyLevel
    nome_file: str
    deleted_chunks: int
    conferma_critica: bool


def _execute_kb_with_decision(
    *,
    pdp: PolicyEngine,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    params: dict[str, Any],
    approved: bool,
    tool_fn: Callable[[], Any],
    log_fn: Callable[..., None],
) -> tuple[PolicyDecision, Any]:
    """Evaluate policy once, enforce HITL gate, execute `tool_fn`, and emit audit log."""
    req = PolicyRequest(
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        params=params,
        delegation_chain=[agent_name],
    )
    decision = enforce_policy(
        engine=pdp,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        params=params,
        delegation_chain=[agent_name],
        log_fn=log_fn,
    )
    if decision.autonomy_level in (AutonomyLevel.SINGLE_APPROVAL, AutonomyLevel.DUAL_APPROVAL) and not approved:
        raise ApprovalRequiredError(decision, req)

    result = tool_fn()
    if callable(log_fn):
        log_fn(
            "POLICY_ENGINE",
            decision.risk_score,
            "TOOL_EXECUTED",
            f"{decision.matched_rule}: eseguito (approved={approved})",
            utente_o_mittente=user.username,
            contesto=f"agent={agent_name};tool={tool_name};action={action_type};ruolo={user.ruolo};reparto={user.reparto}",
        )
    return decision, result


def _verifica_doppia_conferma_se_necessaria(
    decision: PolicyDecision,
    params: dict[str, Any],
    user: CurrentUser,
    tool_name: str,
    log_fn: Callable[..., None],
) -> None:
    """Richiede conferma esplicita e motivata quando il PDP assegna DUAL_APPROVAL."""
    if decision.autonomy_level != AutonomyLevel.DUAL_APPROVAL:
        return

    conferma = bool(params.get("conferma_critica"))
    motivo = str(params.get("motivo_conferma") or "").strip()

    if not conferma or len(motivo) < 5:
        log_fn(
            "POLICY_ENGINE",
            "ALTO",
            "DUAL_APPROVAL_BLOCKED",
            f"Doppia conferma mancante o motivo troppo breve (<5 char) per '{tool_name}'.",
            utente_o_mittente=user.username,
            contesto=f"tool={tool_name};ruolo={user.ruolo};reparto={user.reparto}",
        )
        raise ValueError(
            "Operazione ad alto rischio (DUAL_APPROVAL): richiede conferma_critica=True e motivo_conferma (min. 5 caratteri)."
        )


def tool_kb_search_rbac(
    *,
    query: str,
    user: CurrentUser,
    agent_name: str = "Supervisor",
    top_k: int = 4,
    engine: Optional[PolicyEngine] = None,
    embed_fn: Optional[Callable[[str], Optional[list[float]]]] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> KbSearchOutput:
    """Tool di ricerca RBAC-RAG con enforcement PEP e redazione Output DLP."""
    pdp = engine or TOOL_POLICY_ENGINE
    params = {"query": query, "top_k": top_k}
    dec, chunks = _execute_kb_with_decision(
        pdp=pdp,
        user=user,
        agent_name=agent_name,
        tool_name="kb_search_rbac",
        action_type="read",
        params=params,
        approved=False,
        tool_fn=lambda: recupera_contesto_rbac(
            query=query,
            user=user,
            top_k=top_k,
            embed_fn=embed_fn,
            log_fn=log_fn,
        ),
        log_fn=log_fn,
    )

    raw_context = formatta_contesto_rag_sicuro(chunks)
    dlp = ispeziona_output_dlp(raw_context, destinatario=user.username)

    return KbSearchOutput(
        allowed=dec.allowed,
        autonomy_level=dec.autonomy_level,
        query=query,
        chunks=chunks,
        formatted_context=dlp["testo_redatto"],
        citations=estrai_citazioni_rag(chunks),
        dlp_violations=dlp["violazioni"],
    )


def tool_kb_index_document(
    *,
    nome_file: str,
    titolo: str,
    testo: str,
    user: CurrentUser,
    agent_name: str = "Documenti",
    classification: str = "INTERNO",
    allowed_roles: Optional[Iterable[str]] = None,
    allowed_departments: Optional[Iterable[str]] = None,
    approved: bool = True,
    engine: Optional[PolicyEngine] = None,
    embed_fn: Optional[Callable[[str], Optional[list[float]]]] = None,
    security_check_fn: Optional[Callable[[str, str], dict[str, Any]]] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> KbIndexOutput:
    """Tool di indicizzazione documentale RBAC governato da PolicyEngine/PEP."""
    pdp = engine or TOOL_POLICY_ENGINE
    roles_list = list(allowed_roles) if allowed_roles is not None else []
    depts_list = list(allowed_departments) if allowed_departments is not None else []
    params = {
        "nome_file": nome_file,
        "titolo": titolo,
        "classification": classification,
        "allowed_roles": roles_list,
        "allowed_departments": depts_list,
    }

    def _run_ingest() -> RagIngestResult:
        kwargs_ingest: dict[str, Any] = {
            "nome_file": nome_file,
            "titolo": titolo,
            "testo": testo,
            "user": user,
            "classification": classification,
            "allowed_roles": allowed_roles,
            "allowed_departments": allowed_departments,
            "embed_fn": embed_fn,
            "log_fn": log_fn,
        }
        if security_check_fn is not None:
            kwargs_ingest["security_check_fn"] = security_check_fn
        return indicizza_documento_rbac(**kwargs_ingest)

    dec, ingested = _execute_kb_with_decision(
        pdp=pdp,
        user=user,
        agent_name=agent_name,
        tool_name="kb_index_document",
        action_type="create",
        params=params,
        approved=approved,
        tool_fn=_run_ingest,
        log_fn=log_fn,
    )

    return KbIndexOutput(
        allowed=dec.allowed,
        autonomy_level=dec.autonomy_level,
        result=ingested,
    )


def tool_kb_delete_document(
    *,
    nome_file: str,
    user: CurrentUser,
    agent_name: str = "Documenti",
    conferma_critica: bool = False,
    motivo_conferma: str = "",
    engine: Optional[PolicyEngine] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> KbDeleteOutput:
    """Tool distruttivo di rimozione documento dalla KB con DUAL_APPROVAL e audit."""
    pdp = engine or TOOL_POLICY_ENGINE
    params = {
        "nome_file": nome_file,
        "conferma_critica": conferma_critica,
        "motivo_conferma": motivo_conferma,
    }

    decision = enforce_policy(
        engine=pdp,
        user=user,
        agent_name=agent_name,
        tool_name="kb_delete_document",
        action_type="delete",
        params=params,
        log_fn=log_fn,
    )

    _verifica_doppia_conferma_se_necessaria(
        decision=decision,
        params=params,
        user=user,
        tool_name="kb_delete_document",
        log_fn=log_fn,
    )

    deleted_chunks = 0
    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        init_rag_tables(conn)
        doc = conn.execute(
            "SELECT id, allowed_roles_json, allowed_departments_json FROM kb_documents WHERE nome_file = ?",
            (nome_file,),
        ).fetchone()
        if not doc:
            raise FileNotFoundError(f"Documento '{nome_file}' non presente nella Knowledge Base.")

        doc_id = int(doc["id"])
        try:
            conn.execute("DELETE FROM kb_chunks_fts WHERE document_id = ?", (doc_id,))
        except sqlite3.OperationalError:
            pass
        cur_chunks = conn.execute("DELETE FROM kb_chunks WHERE document_id = ?", (doc_id,))
        deleted_chunks = int(cur_chunks.rowcount or 0)
        conn.execute("DELETE FROM kb_documents WHERE id = ?", (doc_id,))
        conn.commit()

    log_fn(
        "RBAC_RAG",
        "ALTO",
        "DOC_DELETED",
        f"Eliminato documento '{nome_file}' ({deleted_chunks} chunk rimossi). Motivo: {motivo_conferma.strip()}",
        utente_o_mittente=user.username,
        contesto=f"agent={agent_name};ruolo={user.ruolo};reparto={user.reparto}",
    )

    return KbDeleteOutput(
        allowed=decision.allowed,
        autonomy_level=decision.autonomy_level,
        nome_file=nome_file,
        deleted_chunks=deleted_chunks,
        conferma_critica=bool(conferma_critica),
    )