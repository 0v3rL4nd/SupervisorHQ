from __future__ import annotations

import io
import os

from docx import Document
import pymupdf

MAX_BYTES_DOCUMENTO = 15 * 1024 * 1024  # 15 MB


def estrai_testo_da_bytes(
    contenuto: bytes,
    filename: str,
    max_bytes: int = MAX_BYTES_DOCUMENTO,
) -> str:
    """Estrae testo pulito da file PDF, DOCX, TXT o MD con controllo dimensionale."""
    if not isinstance(contenuto, (bytes, bytearray)):
        raise TypeError("Il contenuto del file deve essere in formato bytes.")
    if len(contenuto) > max_bytes:
        raise ValueError(
            f"File '{filename}' troppo grande ({len(contenuto)} byte > limite {max_bytes} byte)."
        )

    ext = os.path.splitext(filename.lower())[1]

    if ext == ".pdf":
        testo_pagine = []
        with pymupdf.open(stream=contenuto, filetype="pdf") as doc:
            for pagina in doc:
                testo_pagine.append(pagina.get_text("text"))
        return "\n".join(testo_pagine).strip()

    if ext == ".docx":
        doc = Document(io.BytesIO(contenuto))
        paragrafi = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                celle = [c.text.strip() for c in row.cells if c.text.strip()]
                if celle:
                    paragrafi.append(" | ".join(celle))
        return "\n".join(paragrafi).strip()

    if ext in {".txt", ".md", ".csv", ".yaml", ".yml", ".json", ".conf", ".cfg", ".ini", ".log", ""}:
        return bytes(contenuto).decode("utf-8", errors="replace").strip()

    raise ValueError(
        f"Formato file non supportato: '{ext}'. Usa PDF, DOCX, TXT, MD, CSV, YAML, JSON o file di testo."
    )