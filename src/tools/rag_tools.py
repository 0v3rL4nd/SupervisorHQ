from __future__ import annotations

import os

import chromadb
import fitz  # PyMuPDF

from src.core.auth import CurrentUser
from src.core.database import registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHROMA_DB_PATH = os.path.join(BASE_DIR, "chroma_db")
DOCS_DIR = os.path.realpath(os.path.join(BASE_DIR, "docs"))

chroma_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
collection = chroma_client.get_or_create_collection(name="manuali_tecnici")
_RAG_TOOL_POLICY = PolicyEngine()


def indicizza_manuali() -> str:
    """Legge i PDF in /docs, li divide in chunk e li salva in ChromaDB."""
    if not os.path.exists(DOCS_DIR):
        os.makedirs(DOCS_DIR, exist_ok=True)
        return "Cartella /docs creata. Inserisci i PDF e riavvia."

    pdf_files = [
        f for f in sorted(os.listdir(DOCS_DIR))
        if not f.startswith(".") and f.lower().endswith(".pdf")
    ]
    if not pdf_files:
        return "Nessun PDF trovato nella cartella /docs."

    print("📚 [RAG] Indicizzazione manuali in corso...")

    for file in pdf_files:
        file_path = os.path.realpath(os.path.join(DOCS_DIR, file))
        if os.path.commonpath([DOCS_DIR, file_path]) != DOCS_DIR or not os.path.isfile(file_path):
            continue

        doc = fitz.open(file_path)
        try:
            testo_completo = "".join(pagina.get_text() for pagina in doc)
        finally:
            doc.close()

        chunks = [testo_completo[i:i + 1000] for i in range(0, len(testo_completo), 1000)]
        ids = [f"{file}_chunk_{i}" for i in range(len(chunks))]
        metadatas = [{"fonte": file, "chunk": i} for i in range(len(chunks))]

        if chunks:
            collection.upsert(
                documents=chunks,
                metadatas=metadatas,
                ids=ids,
            )
    return "Manuali indicizzati con successo."


def cerca_soluzione(query: str, n_risultati: int = 2) -> str:
    """Cerca la soluzione al problema tecnico nei manuali indicizzati."""
    if collection.count() == 0:
        indicizza_manuali()

    risultati = collection.query(
        query_texts=[query],
        n_results=n_risultati,
    )

    documenti_trovati = (risultati.get("documents") or [[]])[0]
    if not documenti_trovati:
        return "Nessuna informazione tecnica trovata nei manuali."

    contesto = "\n\n--- ESTRATTO DAL MANUALE ---\n".join(documenti_trovati)
    return ispeziona_output_dlp(contesto, destinatario="rag_tools")["testo_redatto"]


def cerca_soluzione_protetta(
    query: str,
    n_risultati: int = 2,
    *,
    user: CurrentUser,
    agent_name: str = "Supporto",
) -> str:
    """Variante protetta di cerca_soluzione governata da PolicyEngine + PolicyPEP + DLP."""
    params = {"query": query, "n_risultati": n_risultati}
    dec = _RAG_TOOL_POLICY.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name="docs_read",
            action_type="read",
            params=params,
            delegation_chain=[agent_name],
        )
    )
    eff_approved = True if dec.autonomy_level == AutonomyLevel.AUTO_EXECUTE else False
    return execute_with_policy(
        engine=_RAG_TOOL_POLICY,
        user=user,
        agent_name=agent_name,
        tool_name="docs_read",
        action_type="read",
        tool_fn=lambda **kw: cerca_soluzione(kw["query"], kw["n_risultati"]),
        params=params,
        approved=eff_approved,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )