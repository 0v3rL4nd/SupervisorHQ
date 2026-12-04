from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

import ollama
from pydantic import BaseModel

from src.core.auth import CurrentUser
from src.core.database import (
    get_connection,
    imposta_acl_documento,
    ottieni_acl_documento,
    registra_evento_sicurezza,
    utente_puo_leggere_documento,
)
from src.core.security_guard import analizza_sicurezza_testo

RUOLI_VALIDI = {"admin", "manager", "operatore"}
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
    conn.commit()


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
    try:
        resp = ollama.embed(model=EMBEDDING_MODEL_DEFAULT, input=text)
        embeddings = resp.get("embeddings") if isinstance(resp, dict) else getattr(resp, "embeddings", None)
        if embeddings and isinstance(embeddings[0], list):
            return [float(x) for x in embeddings[0]]
    except Exception:
        return None
    return None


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
            conn.execute(
                """
                INSERT INTO kb_chunks (document_id, chunk_index, content, embedding_json)
                VALUES (?, ?, ?, ?)
                """,
                (doc_id, idx, chunk_text, emb_json),
            )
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

        doc_consentiti: dict[int, sqlite3.Row] = {}
        documenti_filtrati_via = 0
        for d in docs:
            roles = json.loads(d["allowed_roles_json"] or "[]")
            depts = json.loads(d["allowed_departments_json"] or "[]")
            ok_kb = utente_ha_accesso_documento(user, roles, depts)

            # Verifica aggiuntiva su `documenti_acl` se esiste una regola esplicita per il file
            acl_db = ottieni_acl_documento(os.path.basename(d["nome_file"]))
            ok_acl = True
            if acl_db is not None:
                ok_acl, _ = utente_puo_leggere_documento(
                    filename=os.path.basename(d["nome_file"]),
                    assegnazioni=assegnazioni_user,
                    is_admin=is_admin,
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

    risultati: list[RagChunkResult] = []
    for row in chunk_rows:
        doc = doc_consentiti[int(row["document_id"])]
        lex = _lexical_score(query, row["content"])
        score = lex
        if query_emb and row["embedding_json"]:
            try:
                emb_vec = json.loads(row["embedding_json"])
                vec_sim = max(0.0, _cosine_similarity(query_emb, emb_vec))
                score = round(0.7 * vec_sim + 0.3 * lex, 4)
            except Exception:
                score = lex

        risultati.append(
            RagChunkResult(
                chunk_id=int(row["id"]),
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


def recupera_contesto_rag(
    *,
    query: str,
    user: CurrentUser,
    top_k: int = 4,
    embed_fn: Optional[Callable[[str], Optional[list[float]]]] = None,
    log_fn: Callable[..., None] = registra_evento_sicurezza,
) -> list[RagChunkResult]:
    """Alias retrocompatibile di `recupera_contesto_rbac`."""
    return recupera_contesto_rbac(
        query=query,
        user=user,
        top_k=top_k,
        embed_fn=embed_fn,
        log_fn=log_fn,
    )


def verifica_accesso_documento_rag(
    source_path: str,
    username: str,
    assegnazioni: list[dict[str, str]],
    is_admin: bool = False,
) -> tuple[bool, str]:
    """
    Verifica l'ACL granulare del singolo documento prima che i suoi chunk
    vengano inclusi nel contesto dell'LLM. Registra nel Mini-SIEM eventuali accessi negati.
    """
    filename = os.path.basename((source_path or "").strip())
    if not filename:
        return False, "Sorgente documento non identificabile."

    consentito, motivo = utente_puo_leggere_documento(
        filename=filename,
        assegnazioni=assegnazioni,
        is_admin=is_admin,
    )
    if not consentito:
        registra_evento_sicurezza(
            modulo="RAG_ACL",
            livello_rischio="MEDIO",
            azione="DOCUMENT_ACL_DENIED",
            dettaglio=motivo,
            utente_o_mittente=username or "anonimo",
            contesto=filename,
        )
    return consentito, motivo


def filtra_chunk_per_acl(
    chunks: list[dict[str, Any]],
    username: str,
    assegnazioni: list[dict[str, str]],
    is_admin: bool = False,
) -> list[dict[str, Any]]:
    """
    Filtra una lista di chunk recuperati dal retriever scartando quelli provenienti
    da documenti per cui l'utente/agente non possiede i permessi di reparto o ruolo.
    Supporta sia dict con chiave 'source'/'filename' sia oggetti Document LangChain.
    """
    if is_admin:
        return chunks

    ammessi: list[dict[str, Any]] = []
    cache_permessi: dict[str, bool] = {}

    for item in chunks:
        if isinstance(item, dict):
            meta = item.get("metadata") or {}
            src = item.get("source") or item.get("filename") or meta.get("source") or ""
        else:
            meta = getattr(item, "metadata", {}) or {}
            src = meta.get("source") or meta.get("filename") or ""

        fname = os.path.basename(str(src).strip())
        if fname not in cache_permessi:
            ok, _ = verifica_accesso_documento_rag(
                source_path=fname,
                username=username,
                assegnazioni=assegnazioni,
                is_admin=is_admin,
            )
            cache_permessi[fname] = ok

        if cache_permessi[fname]:
            ammessi.append(item)

    return ammessi