from __future__ import annotations

import io
import os
import zipfile

from src.core.db.security_repo import registra_evento_sicurezza

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_UPLOAD_EXTENSIONS = frozenset({".pdf", ".docx", ".txt", ".md", ".csv"})
ALLOWED_CHAT_TEXT_EXTENSIONS = frozenset({".yaml", ".yml", ".json", ".conf", ".cfg", ".ini", ".log"})
ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
IMAGE_MIME_BY_EXT: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

# Backward-compatible alias
ESTENSIONI_UPLOAD_SICURE = ALLOWED_UPLOAD_EXTENSIONS


def _reject_upload(action: str, reason: str, filename: str, risk_level: str = "ALTO") -> tuple[bool, str]:
    registra_evento_sicurezza(
        modulo="UPLOAD_GUARD",
        livello_rischio=risk_level,
        azione=action,
        dettaglio=reason,
        contesto=filename,
    )
    return False, reason


def validate_upload_magic_bytes(content: bytes, filename: str) -> tuple[bool, str]:
    """Validate that an uploaded file's binary signature matches its declared extension."""
    clean_name = os.path.basename(filename or "").strip()
    _, ext = os.path.splitext(clean_name.lower())

    if not clean_name or clean_name.startswith(".") or ext not in ALLOWED_UPLOAD_EXTENSIONS:
        reason = f"Estensione '{ext or 'mancante'}' non consentita. Formati ammessi: {sorted(ALLOWED_UPLOAD_EXTENSIONS)}."
        return _reject_upload("EXTENSION_REJECTED", reason, clean_name)

    if not content:
        return False, "Il file caricato è vuoto."

    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            return _reject_upload(
                "MAGIC_BYTES_MISMATCH",
                "Firma binaria non valida per un documento PDF (Magic Bytes mismatch).",
                clean_name,
            )
        return True, "PDF valido."

    if ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            return _reject_upload(
                "MAGIC_BYTES_MISMATCH",
                "Firma binaria non valida per un documento DOCX (archivio ZIP atteso).",
                clean_name,
            )
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "[Content_Types].xml" not in set(zf.namelist()):
                    raise zipfile.BadZipFile("Missing OOXML structure.")
        except zipfile.BadZipFile:
            return _reject_upload(
                "INVALID_OOXML",
                "Archivio DOCX corrotto o non conforme allo standard OOXML.",
                clean_name,
            )
        return True, "DOCX valido."

    # Plain text (.txt, .md, .csv): reject null bytes and executable shebang scripts
    if b"\x00" in content[:4096] or content.lstrip().startswith(b"#!"):
        return _reject_upload(
            "BINARY_IN_TEXT_REJECTED",
            "Rilevato contenuto binario o script eseguibile in un file testuale.",
            clean_name,
        )

    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return _reject_upload(
            "INVALID_UTF8",
            "Codifica UTF-8 non valida per il file testuale.",
            clean_name,
            risk_level="MEDIO",
        )

    return True, "File testuale valido."


def validate_chat_attachment_magic_bytes(content: bytes, filename: str) -> tuple[bool, str, str]:
    """
    Validate magic bytes for multimodal chat attachments (documents AND PNG/JPG/WEBP images).
    Returns `(is_valid, reason, kind)` where `kind` is `'image'`, `'document'`, or `''`.
    """
    clean_name = os.path.basename(filename or "").strip()
    _, ext = os.path.splitext(clean_name.lower())

    if not clean_name or clean_name.startswith("."):
        ok, reason = _reject_upload("EXTENSION_REJECTED", "Nome file non valido.", clean_name)
        return ok, reason, ""

    if not content:
        return False, "Il file caricato è vuoto.", ""

    if ext in ALLOWED_IMAGE_EXTENSIONS:
        if ext == ".png" and content.startswith(b"\x89PNG\r\n\x1a\n"):
            return True, "Immagine PNG valida.", "image"
        if ext in {".jpg", ".jpeg"} and content.startswith(b"\xff\xd8\xff"):
            return True, "Immagine JPEG valida.", "image"
        if ext == ".webp" and len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
            return True, "Immagine WEBP valida.", "image"
        ok, reason = _reject_upload(
            "MAGIC_BYTES_MISMATCH",
            f"Firma binaria non valida per l'immagine '{ext}' (Magic Bytes mismatch).",
            clean_name,
        )
        return ok, reason, ""

    if ext in ALLOWED_CHAT_TEXT_EXTENSIONS:
        if b"\x00" in content[:4096] or content.lstrip().startswith(b"#!"):
            ok, reason = _reject_upload(
                "BINARY_IN_TEXT_REJECTED",
                "Rilevato contenuto binario o script eseguibile in un file testuale di configurazione.",
                clean_name,
            )
            return ok, reason, ""
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            ok, reason = _reject_upload(
                "INVALID_UTF8",
                "Codifica UTF-8 non valida per il file di configurazione.",
                clean_name,
                risk_level="MEDIO",
            )
            return ok, reason, ""
        return True, "File testuale/configurazione valido.", "document"

    ok, reason = validate_upload_magic_bytes(content, filename)
    return ok, reason, ("document" if ok else "")


# Backward-compatible alias
valida_magic_bytes_upload = validate_upload_magic_bytes
