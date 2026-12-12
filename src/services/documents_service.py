"""Company documents archive, ACL normalization, upload validation, and RBAC Knowledge Base indexing service."""

from __future__ import annotations

import os
from typing import Any

from src.core.auth import CurrentUser
from src.core.config import DOCS_DIR
from src.core.db import (
    imposta_acl_documento,
    ottieni_acl_documento,
    registra_evento_sicurezza,
    utente_puo_leggere_documento,
)
from src.core.rbac_rag import indicizza_documento_rbac
from src.core.security import (
    analizza_sicurezza_testo,
    resolve_safe_docs_path,
    valida_magic_bytes_upload,
)
from src.tools.document_parser import estrai_testo_da_bytes

VALID_CONFIDENTIALITY_LEVELS = {"PUBBLICO", "INTERNO", "RISERVATO", "CONFIDENZIALE"}
VALID_DOCUMENT_ROLES = {"admin", "manager", "operatore"}


def sync_kb_index(docs_dir: str = DOCS_DIR) -> str:
    """Index all valid files inside `docs_dir` into the SQLite RBAC-RAG store respecting ACLs."""
    system_indexer = CurrentUser(
        username="system_kb_indexer",
        ruolo="admin",
        reparto="Direzione",
        jti="system:kb-sync",
    )
    indexed_count = 0

    for name in sorted(os.listdir(docs_dir)):
        if name.startswith("."):
            continue
        full = os.path.join(docs_dir, name)
        if not os.path.isfile(full):
            continue

        with open(full, "rb") as f:
            content = f.read()

        text = estrai_testo_da_bytes(content, name)
        if not text or not text.strip():
            continue

        acl = ottieni_acl_documento(name) or {
            "livello_riservatezza": "INTERNO",
            "reparti_autorizzati": [],
            "ruoli_autorizzati": ["admin", "manager", "operatore"],
        }
        try:
            indicizza_documento_rbac(
                nome_file=name,
                titolo=name,
                testo=text,
                user=system_indexer,
                classification=acl["livello_riservatezza"],
                allowed_roles=acl["ruoli_autorizzati"],
                allowed_departments=acl["reparti_autorizzati"] or ["*"],
            )
            indexed_count += 1
        except Exception:
            continue

    return f"Knowledge Base RBAC sincronizzata ({indexed_count} documenti indicizzati)."


def list_accessible_documents(user: CurrentUser, docs_dir: str = DOCS_DIR) -> list[dict[str, Any]]:
    """Return all files in `docs_dir` filtered by the employee's department/role ACL."""
    assignments = [a.model_dump() for a in user.tutte_le_assegnazioni()]
    files: list[dict[str, Any]] = []
    for name in sorted(os.listdir(docs_dir)):
        full = os.path.join(docs_dir, name)
        if not os.path.isfile(full):
            continue
        ok, _ = utente_puo_leggere_documento(name, assignments, is_admin=user.is_admin)
        if not ok:
            continue
        acl = ottieni_acl_documento(name) or {
            "livello_riservatezza": "INTERNO",
            "reparti_autorizzati": ["Tutti"],
            "ruoli_autorizzati": ["admin", "manager", "operatore"],
        }
        stat = os.stat(full)
        files.append({
            "nome": name,
            "dimensione_kb": round(stat.st_size / 1024, 1),
            "livello_riservatezza": acl["livello_riservatezza"],
            "reparti_autorizzati": acl["reparti_autorizzati"] or ["Tutti"],
        })
    return files


def resolve_document_for_download(
    filename: str,
    user: CurrentUser,
    docs_dir: str = DOCS_DIR,
) -> tuple[str, str]:
    """Validate path traversal/symlink sandbox and ACL for a single document download."""
    if "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError("Percorso file non valido.")

    safe_name = os.path.basename(filename)
    target = resolve_safe_docs_path(
        safe_name,
        docs_dir=docs_dir,
        audit_context="documents_download",
    )
    if not target:
        raise FileNotFoundError("Documento non trovato.")

    assignments = [a.model_dump() for a in user.tutte_le_assegnazioni()]
    ok, reason = utente_puo_leggere_documento(safe_name, assignments, is_admin=user.is_admin)
    if not ok:
        registra_evento_sicurezza(
            modulo="RAG_ACL",
            livello_rischio="MEDIO",
            azione="DOCUMENT_DOWNLOAD_DENIED",
            dettaglio=reason,
            utente_o_mittente=user.username,
            contesto=safe_name,
        )
        raise PermissionError(reason)

    return target, safe_name


def normalize_document_acl(
    confidentiality: str,
    departments_csv: str,
    roles_csv: str,
) -> tuple[str, list[str], list[str]]:
    """Normalize confidentiality level, allowed departments, and allowed roles."""
    level_norm = (confidentiality or "INTERNO").strip().upper()
    if level_norm not in VALID_CONFIDENTIALITY_LEVELS:
        level_norm = "INTERNO"

    departments = [
        r.strip()
        for r in (departments_csv or "").split(",")
        if r.strip() and r.strip().lower() != "tutti"
    ]
    roles = [
        r.strip().lower()
        for r in (roles_csv or "").split(",")
        if r.strip().lower() in VALID_DOCUMENT_ROLES
    ] or ["admin", "manager", "operatore"]

    if level_norm == "CONFIDENZIALE":
        roles = [r for r in roles if r in {"admin", "manager"}] or ["admin", "manager"]

    return level_norm, departments, roles


def validate_and_store_document(
    filename: str,
    content: bytes,
    user: CurrentUser,
    confidentiality: str,
    departments_csv: str,
    roles_csv: str,
    docs_dir: str = DOCS_DIR,
) -> dict[str, Any]:
    """Run magic-bytes validation, text extraction, Semantic Firewall, save file, set ACL, and sync KB."""
    valid, reason = valida_magic_bytes_upload(content, filename)
    if not valid:
        raise ValueError(reason)

    extracted_text = estrai_testo_da_bytes(content, filename)
    if extracted_text:
        check_sec = analizza_sicurezza_testo(
            extracted_text,
            f"upload documento '{filename}' ({user.username})",
        )
        if not check_sec["sicuro"]:
            raise PermissionError(
                f"Upload bloccato dal Semantic Firewall ({check_sec['livello_rischio']}): {check_sec['motivo']}"
            )

    level_norm, departments, roles = normalize_document_acl(
        confidentiality=confidentiality,
        departments_csv=departments_csv,
        roles_csv=roles_csv,
    )

    dest = os.path.join(docs_dir, filename)
    with open(dest, "wb") as f:
        f.write(content)

    imposta_acl_documento(
        filename=filename,
        reparti_autorizzati=departments,
        ruoli_autorizzati=roles,
        livello_riservatezza=level_norm,
        caricato_da=user.username,
    )

    kb_status = sync_kb_index(docs_dir=docs_dir)
    return {
        "status": "ok",
        "nome": filename,
        "filename": filename,
        "acl": {
            "livello_riservatezza": level_norm,
            "reparti_autorizzati": departments or ["Tutti"],
            "ruoli_autorizzati": roles,
        },
        "messaggio": f"File '{filename}' caricato con profilo ACL {level_norm}. {kb_status}",
    }


def delete_document(filename: str, docs_dir: str = DOCS_DIR) -> str:
    """Safely delete a document inside `docs_dir` and resynchronize the KB index."""
    safe_name = os.path.basename(filename)
    target = resolve_safe_docs_path(safe_name, docs_dir=docs_dir, audit_context="documents_delete")
    if not target:
        raise FileNotFoundError("Documento non trovato.")
    os.remove(target)
    sync_kb_index(docs_dir=docs_dir)
    return safe_name
