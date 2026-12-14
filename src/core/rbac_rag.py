from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

from src.core.llm_router import genera_embedding_llm
from pydantic import BaseModel

from src.core.auth import CurrentUser
from src.core.db import (
    get_connection,
    imposta_acl_documento,
    registra_evento_sicurezza,
)
from src.core.config import VALID_ROLES as RUOLI_VALIDI
from src.core.security import analizza_sicurezza_testo

CLASSIFICAZIONI_VALIDE = {"PUBBLICO", "INTERNO", "RISERVATO", "CONFIDENZIALE"}
EMBEDDING_MODEL_DEFAULT = "nomic-embed-text"


class RagChunkResult(BaseModel):
    chunk_id: int
    document_id: int
    nome_file: str
    titolo: str
    classification: str
    chunk_index: int
    score: float
    content: str


class RagIngestResult(BaseModel):
    document_id: int
    nome_file: str
    titolo: str
    classification: str
    allowed_roles: list[str]
    allowed_departments: list[str]
    chunks_indexed: int


def init_rag_tables(conn: sqlite3.Connection) -> None:
    """Crea le tabelle per documenti indicizzati e chunk con metadati RBAC."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_file TEXT UNIQUE NOT NULL,
            titolo TEXT NOT NULL,
            classification TEXT NOT NULL DEFAULT 'INTERNO',
            allowed_roles_json TEXT NOT NULL,
            allowed_departments_json TEXT NOT NULL,
            uploaded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES kb_documents(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            embedding_json TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(document_id)")
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                content,
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                tokenize='unicode61 remove_diacritics 2'
            )
            """
        )
    except sqlite3.OperationalError:
        pass
    conn.commit()


def _build_fts_query(query: str) -> str:
    """Convert a natural-language query into a safe FTS5 OR-prefix MATCH expression."""
    tokens = [t for t in re.findall(r"[A-Za-z0-9À-ÖØ-öø-ÿ_]+", (query or "").lower()) if len(t) >= 2]
    unique_tokens = list(dict.fromkeys(tokens))[:12]
    if not unique_tokens:
        return ""
    return " OR ".join(f'"{tok}"*' for tok in unique_tokens)


def _query_fts5_ranks(
    conn: sqlite3.Connection,
    query: str,
    allowed_doc_ids: set[int],
) -> dict[int, int]:
    """Return {chunk_id: 1-based BM25 rank} restricted strictly to RBAC-authorized document IDs."""
    fts_q = _build_fts_query(query)
    if not fts_q or not allowed_doc_ids:
        return {}
    try:
        # Backfill FTS5 lazily if chunks exist from an older DB without FTS rows
        has_fts = conn.execute("SELECT 1 FROM kb_chunks_fts LIMIT 1").fetchone()
        if not has_fts:
            conn.execute(
                "INSERT INTO kb_chunks_fts (content, chunk_id, document_id) "
                "SELECT content, id, document_id FROM kb_chunks"
            )
            conn.commit()

        placeholders = ",".join("?" for _ in allowed_doc_ids)
        rows = conn.execute(
            f"""
            SELECT chunk_id, bm25(kb_chunks_fts) AS rank_score
            FROM kb_chunks_fts
            WHERE kb_chunks_fts MATCH ?
              AND document_id IN ({placeholders})
            ORDER BY rank_score ASC
            LIMIT 40
            """,
            (fts_q, *allowed_doc_ids),
        ).fetchall()
        return {int(r["chunk_id"]): idx + 1 for idx, r in enumerate(rows)}
    except sqlite3.OperationalError:
        return {}


def _normalizza_ruoli(
    roles: Optional[Iterable[str]],
    uploader: CurrentUser,
    classification: str = "INTERNO",
) -> list[str]:
    if not roles:
        if classification == "CONFIDENZIALE" or uploader.ruolo == "manager":
            return ["admin", "manager"]
        if uploader.ruolo == "admin":
            return ["admin", "manager", "operatore"]
        return ["admin", uploader.ruolo]

    puliti = sorted({r.strip().lower() for r in roles if r and r.strip().lower() in RUOLI_VALIDI})
    if classification == "CONFIDENZIALE":
        puliti = [r for r in puliti if r in {"admin", "manager"}]
    if "admin" not in puliti:
        puliti.append("admin")
    return sorted(set(puliti))


def _normalizza_reparti(departments: Optional[Iterable[str]], uploader: CurrentUser) -> list[str]:
    if not departments:
        if uploader.ruolo == "admin":
            return ["*"]
        return [uploader.reparto or "Generale"]

    puliti = [d.strip() for d in departments if d and d.strip()]
    if not puliti:
        return [uploader.reparto or "Generale"]
    if "*" in puliti or any(d.lower() == "tutti" for d in puliti):
        return ["*"]
    return sorted(set(puliti))


def _normalizza_classificazione(classification: Optional[str]) -> str:
    c = (classification or "INTERNO").strip().upper()
    return c if c in CLASSIFICAZIONI_VALIDE else "INTERNO"


def chunk_testo(testo: str, max_chars: int = 700, overlap: int = 100) -> list[str]:
    """Suddivide il testo in chunk ordinati rispettando i confini di riga/frase quando possibile."""
    pulito = (testo or "").strip()
    if not pulito:
        return []
    if len(pulito) <= max_chars:
        return [pulito]

    chunks: list[str] = []
    start = 0
    length = len(pulito)
    step = max(1, max_chars - max(0, overlap))

    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            sep = pulito.rfind("\n", start + step // 2, end)
            if sep == -1:
                sep = pulito.rfind(". ", start + step // 2, end)
            if sep != -1 and sep > start:
                end = sep + 1

        pezzo = pulito[start:end].strip()
        if pezzo:
            chunks.append(pezzo)
        if end >= length:
            break
        start = max(start + 1, end - overlap) if overlap > 0 else end

    return chunks

def _default_embed_fn(text: str) -> Optional[list[float]]:
    return genera_embedding_llm(text, model=EMBEDDING_MODEL_DEFAULT)

def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _lexical_score(query: str, content: str) -> float:
    q_tokens = {t for t in re.findall(r"\w+", query.lower()) if len(t) > 1}
    if not q_tokens:
        return 0.0
    c_tokens = re.findall(r"\w+", content.lower())
    if not c_tokens:
        return 0.0
    c_set = set(c_tokens)
    overlap = len(q_tokens & c_set)
    return round(overlap / len(q_tokens), 4)


def utente_ha_accesso_documento(
    user: CurrentUser,
    allowed_roles: list[str],
    allowed_departments: list[str],
) -> bool:
    """Valuta in modo deterministico se CurrentUser (anche multi-ruolo) può leggere un documento della KB."""
    roles_norm = {r.strip().lower() for r in allowed_roles if r}
    if not roles_norm:
        return False

    if getattr(user, "is_admin", False) or (user.ruolo or "").strip().lower() == "admin":
        return "admin" in roles_norm

    depts_norm = {d.strip().lower() for d in allowed_departments if d}
    wildcard_dept = "*" in depts_norm or "tutti" in depts_norm

    assegnazioni = user.tutte_le_assegnazioni() if hasattr(user, "tutte_le_assegnazioni") else []
    if not assegnazioni:
        ruolo = (user.ruolo or "").strip().lower()
        reparto = (user.reparto or "").strip().lower()
        return ruolo in roles_norm and (wildcard_dept or (bool(reparto) and reparto in depts_norm))

    for ass in assegnazioni:
        r = (ass.ruolo or "").strip().lower()
        d = (ass.reparto or "").strip().lower()
        if r in roles_norm and (wildcard_dept or (bool(d) and d in depts_norm)):
            return True

    return False


def indicizza_documento_rbac(
    *,
    nome_file: str,
    titolo: str,
    testo: str,
    user: CurrentUser,
    classification: str = "INTERNO",
    allowed_roles: Optional[Iterable[str]] = None,
    allowed_departments: Optional[Iterable[str]] = None,
    embed_fn: Optional[Callable[[str], Optional[list[float]]]] = None,
    security_check_fn: Optional[Callable[[str, str], dict[str, Any]]] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> RagIngestResult:
    """Scansiona, suddivide e indicizza un documento con metadati RBAC su SQLite."""
    if not testo or not testo.strip():
        raise ValueError("Il testo del documento è vuoto.")

    checker = security_check_fn or analizza_sicurezza_testo
    check = checker(testo, f"rag_ingest:{nome_file}")
    if not check.get("sicuro", False):
        raise PermissionError(
            f"Documento '{nome_file}' bloccato dal Semantic Firewall: {check.get('motivo', 'rischio rilevato')}"
        )

    class_norm = _normalizza_classificazione(classification)
    roles_norm = _normalizza_ruoli(allowed_roles, user, classification=class_norm)
    depts_norm = _normalizza_reparti(allowed_departments, user)
    chunks = chunk_testo(testo)
    if not chunks:
        raise ValueError("Nessun chunk generato dal documento.")

    embedder = embed_fn or _default_embed_fn
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        init_rag_tables(conn)
        old_doc = conn.execute("SELECT id FROM kb_documents WHERE nome_file = ?", (nome_file,)).fetchone()
        if old_doc:
            try:
                conn.execute("DELETE FROM kb_chunks_fts WHERE document_id = ?", (int(old_doc["id"]),))
            except sqlite3.OperationalError:
                pass
        conn.execute("DELETE FROM kb_documents WHERE nome_file = ?", (nome_file,))
        cur = conn.execute(
            """
            INSERT INTO kb_documents (
                nome_file, titolo, classification, allowed_roles_json,
                allowed_departments_json, uploaded_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nome_file,
                titolo.strip() or nome_file,
                class_norm,
                json.dumps(roles_norm),
                json.dumps(depts_norm),
                user.username,
                now_iso,
            ),
        )
        doc_id = int(cur.lastrowid)

        for idx, chunk_text in enumerate(chunks):
            emb = embedder(chunk_text)
            emb_json = json.dumps(emb) if emb else None
            c_cur = conn.execute(
                """
                INSERT INTO kb_chunks (document_id, chunk_index, content, embedding_json)
                VALUES (?, ?, ?, ?)
                """,
                (doc_id, idx, chunk_text, emb_json),
            )
            chunk_id = int(c_cur.lastrowid)
            try:
                conn.execute(
                    "INSERT INTO kb_chunks_fts (content, chunk_id, document_id) VALUES (?, ?, ?)",
                    (chunk_text, chunk_id, doc_id),
                )
            except sqlite3.OperationalError:
                pass
        conn.commit()

    # Sincronizza anche la tabella granulare `documenti_acl` se inizializzata
    try:
        reparti_acl = [] if "*" in depts_norm else depts_norm
        imposta_acl_documento(
            filename=os.path.basename(nome_file),
            reparti_autorizzati=reparti_acl,
            ruoli_autorizzati=roles_norm,
            livello_riservatezza=class_norm,
            caricato_da=user.username,
        )
    except Exception:
        pass

    log_fn(
        "RBAC_RAG",
        "BASSO",
        "DOC_INDEXED",
        f"Indicizzato '{nome_file}' ({len(chunks)} chunk, class={class_norm}, roles={roles_norm}, depts={depts_norm})",
        utente_o_mittente=user.username,
        contesto=f"reparto={user.reparto}",
    )

    return RagIngestResult(
        document_id=doc_id,
        nome_file=nome_file,
        titolo=titolo.strip() or nome_file,
        classification=class_norm,
        allowed_roles=roles_norm,
        allowed_departments=depts_norm,
        chunks_indexed=len(chunks),
    )


def estrai_citazioni_rag(chunks: list[RagChunkResult]) -> list[dict[str, Any]]:
    """Build structured, UI-ready citation metadata from RBAC-filtered RAG chunks."""
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for c in chunks:
        key = (c.nome_file, c.chunk_index)
        if key in seen:
            continue
        seen.add(key)
        snippet = (c.content or "").strip().replace("\n", " ")
        if len(snippet) > 160:
            snippet = snippet[:157].rstrip() + "..."
        citations.append(
            {
                "nome_file": c.nome_file,
                "titolo": c.titolo,
                "classification": c.classification,
                "chunk_index": c.chunk_index,
                "score": c.score,
                "estratto": snippet,
            }
        )
    return citations


def formatta_contesto_rag_sicuro(chunks: list[RagChunkResult]) -> str:
    """Formatta i chunk autorizzati dentro un blocco non fidato per il prompt LLM."""
    if not chunks:
        return "Nessun documento aziendale pertinente o autorizzato trovato."

    parti: list[str] = ["<retrieved_kb_context>"]
    for c in chunks:
        parti.append(
            f"[Fonte: {c.nome_file} | Titolo: {c.titolo} | Classifica: {c.classification} | Chunk #{c.chunk_index}]\n"
            f"{c.content}"
        )
    parti.append("</retrieved_kb_context>")
    return "\n---\n".join(parti)


def recupera_contesto_rbac(
    *,
    query: str,
    user: CurrentUser,
    top_k: int = 4,
    embed_fn: Optional[Callable[[str], Optional[list[float]]]] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> list[RagChunkResult]:
    """Applica il filtro RBAC + ACL per singolo documento prima del ranking e restituisce solo i chunk autorizzati."""
    if not query or not query.strip():
        return []

    embedder = embed_fn or _default_embed_fn
    query_emb = embedder(query)
    assegnazioni_user = (
        [a.model_dump() for a in user.tutte_le_assegnazioni()]
        if hasattr(user, "tutte_le_assegnazioni")
        else [{"ruolo": user.ruolo, "reparto": user.reparto}]
    )
    is_admin = bool(getattr(user, "is_admin", False) or (user.ruolo or "").strip().lower() == "admin")

    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        init_rag_tables(conn)
        docs = conn.execute(
            """
            SELECT id, nome_file, titolo, classification, allowed_roles_json, allowed_departments_json
            FROM kb_documents
            """
        ).fetchall()

        # Batch-load explicit per-document ACL rules once on the open connection
        acl_by_filename: dict[str, tuple[set[str], set[str]]] = {}
        try:
            acl_rows = conn.execute(
                "SELECT filename, reparti_autorizzati_json, ruoli_autorizzati_json FROM documenti_acl"
            ).fetchall()
            for r in acl_rows:
                reparti_set = {x.strip().lower() for x in json.loads(r["reparti_autorizzati_json"] or "[]") if x}
                ruoli_set = {x.strip().lower() for x in json.loads(r["ruoli_autorizzati_json"] or "[]") if x}
                acl_by_filename[r["filename"]] = (reparti_set, ruoli_set)
        except sqlite3.OperationalError:
            pass

        doc_consentiti: dict[int, sqlite3.Row] = {}
        documenti_filtrati_via = 0
        for d in docs:
            roles = json.loads(d["allowed_roles_json"] or "[]")
            depts = json.loads(d["allowed_departments_json"] or "[]")
            ok_kb = utente_ha_accesso_documento(user, roles, depts)

            # Additional check against `documenti_acl` when an explicit file rule exists
            acl_entry = acl_by_filename.get(os.path.basename(d["nome_file"]))
            ok_acl = True
            if acl_entry is not None and not is_admin:
                reparti_ammessi, ruoli_ammessi = acl_entry
                ok_acl = any(
                    (
                        (not reparti_ammessi)
                        or ("tutti" in reparti_ammessi)
                        or ((a.get("reparto") or "").strip().lower() in reparti_ammessi)
                    )
                    and (
                        (not ruoli_ammessi)
                        or ((a.get("ruolo") or "").strip().lower() in ruoli_ammessi)
                    )
                    for a in assegnazioni_user
                )

            if ok_kb and ok_acl:
                doc_consentiti[int(d["id"])] = d
            else:
                documenti_filtrati_via += 1

        if not doc_consentiti:
            if documenti_filtrati_via > 0:
                log_fn(
                    "RBAC_RAG",
                    "MEDIO",
                    "ACCESS_FILTERED",
                    f"Filtrati {documenti_filtrati_via} documenti non autorizzati per query KB.",
                    utente_o_mittente=user.username,
                    contesto=f"ruolo={user.ruolo};reparto={user.reparto}",
                )
            return []

        placeholders = ",".join("?" for _ in doc_consentiti)
        chunk_rows = conn.execute(
            f"""
            SELECT id, document_id, chunk_index, content, embedding_json
            FROM kb_chunks
            WHERE document_id IN ({placeholders})
            """,
            tuple(doc_consentiti.keys()),
        ).fetchall()
        fts_ranks = _query_fts5_ranks(conn, query, set(doc_consentiti.keys()))

    # Compute dense vector similarity ranks and lexical scores for hybrid Reciprocal Rank Fusion (RRF)
    dense_scores: dict[int, float] = {}
    lex_scores: dict[int, float] = {}
    for row in chunk_rows:
        cid = int(row["id"])
        lex_scores[cid] = _lexical_score(query, row["content"])
        if query_emb and row["embedding_json"]:
            try:
                emb_vec = json.loads(row["embedding_json"])
                dense_scores[cid] = max(0.0, _cosine_similarity(query_emb, emb_vec))
            except Exception:
                pass

    dense_ranks: dict[int, int] = {}
    if dense_scores:
        ordered_dense = sorted(dense_scores.items(), key=lambda kv: kv[1], reverse=True)
        dense_ranks = {cid: idx + 1 for idx, (cid, val) in enumerate(ordered_dense) if val > 0.0}

    rrf_k = 60.0
    risultati: list[RagChunkResult] = []
    for row in chunk_rows:
        cid = int(row["id"])
        doc = doc_consentiti[int(row["document_id"])]
        lex = lex_scores.get(cid, 0.0)
        vec_sim = dense_scores.get(cid, 0.0)
        fts_rank = fts_ranks.get(cid)
        dense_rank = dense_ranks.get(cid)

        # Hybrid RRF (FTS5 BM25 + Dense Vector) blended with direct lexical/semantic signal
        rrf_score = 0.0
        if fts_rank is not None:
            rrf_score += 1.0 / (rrf_k + fts_rank)
        if dense_rank is not None:
            rrf_score += 1.2 / (rrf_k + dense_rank)

        if fts_rank is not None or dense_rank is not None:
            score = round(rrf_score * 30.0 + 0.35 * vec_sim + 0.15 * lex, 4)
        else:
            score = round(lex, 4)

        risultati.append(
            RagChunkResult(
                chunk_id=cid,
                document_id=int(doc["id"]),
                nome_file=doc["nome_file"],
                titolo=doc["titolo"],
                classification=doc["classification"],
                chunk_index=int(row["chunk_index"]),
                score=score,
                content=row["content"],
            )
        )

    risultati.sort(key=lambda item: item.score, reverse=True)
    return risultati[: max(1, top_k)]