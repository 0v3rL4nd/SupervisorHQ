import os
from fastapi import Request

from src.core.database import get_connection, inizializza_database
from src.workflow.graph import compila_grafo_ufficio

API_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(API_DIR, "static")
BASE_DIR = os.path.dirname(os.path.dirname(API_DIR))
DOCS_DIR = os.path.join(BASE_DIR, "docs")

os.makedirs(DOCS_DIR, exist_ok=True)
if not os.path.isdir(STATIC_DIR):
    raise RuntimeError(f"Cartella static non trovata in: {STATIC_DIR}")

inizializza_database()

print("⚙️ Compilazione Grafo LangGraph in corso...")
ufficio = compila_grafo_ufficio()
print("✅ Ufficio operativo e pronto a ricevere richieste.")

CACHE_EMAIL_PER_UTENTE: dict[str, list] = {}


def ottieni_ip_client(request: Request) -> str:
    """Estrae l'IP del client (supporta eventuali reverse proxy tramite X-Forwarded-For)."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"