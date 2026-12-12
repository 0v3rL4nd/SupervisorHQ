"""Unified filesystem sandbox confining document reads and attachments strictly inside docs/."""

from __future__ import annotations

import os
from typing import Iterable, Optional

from src.core.config import BASE_DIR, DOCS_DIR


def _log_sandbox_violation(path_or_name: str, audit_context: Optional[str]) -> None:
    if not audit_context:
        return
    try:
        from src.core.db import registra_evento_sicurezza

        registra_evento_sicurezza(
            modulo="SANDBOX",
            livello_rischio="ALTO",
            azione="BLOCCATO",
            dettaglio=f"Tentativo di accesso file fuori sandbox docs/: '{path_or_name}'",
            contesto=audit_context,
        )
    except Exception:
        pass


def resolve_safe_docs_path(
    path_or_name: str,
    *,
    docs_dir: Optional[str] = None,
    base_dir: Optional[str] = None,
    base_relative: bool = False,
    allowed_extensions: Optional[Iterable[str]] = None,
    block_dotfiles: bool = False,
    audit_context: Optional[str] = None,
) -> Optional[str]:
    """
    Resolve a path or filename and verify it points to a real file strictly inside `docs/`.

    Blocks path traversal (`../`), external symlinks, directories, and optionally dotfiles
    or disallowed extensions.
    """
    if not path_or_name or not path_or_name.strip():
        return None

    docs_real = os.path.realpath(docs_dir or DOCS_DIR)
    candidate = path_or_name.strip()
    if os.path.isabs(candidate):
        target = candidate
    elif base_relative:
        target = os.path.join(base_dir or BASE_DIR, candidate)
    else:
        target = os.path.join(docs_real, candidate)

    target_real = os.path.realpath(target)
    try:
        inside_docs = os.path.commonpath([docs_real, target_real]) == docs_real
    except ValueError:
        inside_docs = False

    if not inside_docs or target_real == docs_real:
        _log_sandbox_violation(path_or_name, audit_context)
        return None

    if not os.path.isfile(target_real):
        return None

    filename = os.path.basename(target_real)
    if block_dotfiles and filename.startswith("."):
        return None

    if allowed_extensions is not None:
        ext_set = {e.lower() for e in allowed_extensions}
        _, ext = os.path.splitext(filename.lower())
        if ext not in ext_set:
            return None

    return target_real


def find_docs_file(
    query: str,
    *,
    docs_dir: Optional[str] = None,
    base_dir: Optional[str] = None,
    allowed_extensions: Optional[Iterable[str]] = None,
    block_dotfiles: bool = False,
    recursive: bool = False,
    return_relative_to_base: bool = False,
    audit_context: Optional[str] = None,
) -> Optional[str]:
    """Search for a document exclusively inside `docs/` with traversal protection."""
    if not query or not query.strip():
        return None

    docs_real = os.path.realpath(docs_dir or DOCS_DIR)
    base_real = os.path.realpath(base_dir or BASE_DIR)

    if not recursive and ("/" in query or "\\" in query or ".." in query):
        resolved = resolve_safe_docs_path(
            query,
            docs_dir=docs_real,
            allowed_extensions=allowed_extensions,
            block_dotfiles=block_dotfiles,
            audit_context=audit_context,
        )
        if resolved and return_relative_to_base:
            return os.path.relpath(resolved, base_real)
        return resolved

    if not os.path.isdir(docs_real):
        return None

    if not recursive:
        direct = resolve_safe_docs_path(
            query,
            docs_dir=docs_real,
            allowed_extensions=allowed_extensions,
            block_dotfiles=block_dotfiles,
            audit_context=audit_context,
        )
        if direct:
            return os.path.relpath(direct, base_real) if return_relative_to_base else direct

    target = os.path.basename(query.strip()).lower()
    if not target or (block_dotfiles and target.startswith(".")):
        return None

    ext_set = {e.lower() for e in allowed_extensions} if allowed_extensions is not None else None

    if recursive:
        for root, _, files in os.walk(docs_real):
            for fname in sorted(files):
                if block_dotfiles and fname.startswith("."):
                    continue
                if ext_set is not None and os.path.splitext(fname.lower())[1] not in ext_set:
                    continue
                if target in fname.lower() or fname.lower() in target:
                    abs_path = resolve_safe_docs_path(
                        os.path.join(root, fname),
                        docs_dir=docs_real,
                        allowed_extensions=ext_set,
                        block_dotfiles=block_dotfiles,
                    )
                    if abs_path:
                        return os.path.relpath(abs_path, base_real) if return_relative_to_base else abs_path
        return None

    for fname in sorted(os.listdir(docs_real)):
        if block_dotfiles and fname.startswith("."):
            continue
        if ext_set is not None and os.path.splitext(fname.lower())[1] not in ext_set:
            continue
        if target in fname.lower():
            resolved = resolve_safe_docs_path(
                fname,
                docs_dir=docs_real,
                allowed_extensions=ext_set,
                block_dotfiles=block_dotfiles,
                audit_context=audit_context,
            )
            if resolved:
                return os.path.relpath(resolved, base_real) if return_relative_to_base else resolved
    return None
