"""Gmail API client tools with unified docs/ attachment sandboxing, Output DLP, and recursive MIME parsing."""

from __future__ import annotations

import base64
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import mimetypes
import os

from googleapiclient.discovery import build

from src.core.auth import CurrentUser
from src.core.config import DOCS_DIR
from src.core.google_auth import ottieni_credenziali_utente
from src.core.security import find_docs_file, ispeziona_output_dlp, resolve_safe_docs_path
from src.tools._policy import run_protected_tool

os.makedirs(DOCS_DIR, exist_ok=True)


def risolvi_percorso_sicuro_docs(percorso_o_nome: str) -> str | None:
    """Resolve a path or filename strictly inside `docs/`, blocking traversal and external symlinks."""
    return resolve_safe_docs_path(
        percorso_o_nome,
        docs_dir=DOCS_DIR,
        audit_context="email_attachments_sandbox",
    )


def cerca_allegato_in_docs(nome_richiesto: str) -> str | None:
    """Search for an attachment strictly inside `docs/` (exact or safe substring match)."""
    return find_docs_file(
        nome_richiesto,
        docs_dir=DOCS_DIR,
        recursive=False,
        return_relative_to_base=False,
        audit_context="email_attachments_sandbox",
    )


def _ottieni_servizio_gmail(username: str = "admin"):
    creds = ottieni_credenziali_utente(username)
    return build("gmail", "v1", credentials=creds)


def _find_plain_text_part(part: dict) -> str | None:
    """Recursively locate and decode the first `text/plain` leaf in a Gmail MIME tree."""
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace").strip()

    for sub in part.get("parts") or []:
        if isinstance(sub, dict):
            found = _find_plain_text_part(sub)
            if found:
                return found
    return None


def _estrai_testo_email(payload: dict, snippet: str = "") -> str:
    """Extract `text/plain` body recursively from Gmail MIME payload with snippet fallback."""
    return _find_plain_text_part(payload) or snippet


def leggi_tutte_le_email(username: str = "admin", limite: int = 10) -> list[dict]:
    """Scarica le ultime email dell'utente specificato marcando quelle in arrivo e non lette."""
    service = _ottieni_servizio_gmail(username)
    risultati = service.users().messages().list(userId="me", maxResults=limite).execute()
    messaggi = risultati.get("messages", [])
    email_lista = []

    for msg in messaggi:
        dettaglio = service.users().messages().get(
            userId="me", id=msg["id"], format="full"
        ).execute()

        labels = dettaglio.get("labelIds", [])
        payload = dettaglio.get("payload", {})
        headers = payload.get("headers", [])
        mittente = next((h["value"] for h in headers if h["name"].lower() == "from"), "Sconosciuto")
        oggetto = next((h["value"] for h in headers if h["name"].lower() == "subject"), "(Senza oggetto)")
        testo = _estrai_testo_email(payload, dettaglio.get("snippet", ""))

        email_lista.append({
            "id": msg["id"],
            "mittente": mittente,
            "oggetto": oggetto,
            "testo": testo,
            "in_arrivo": ("INBOX" in labels) and ("SENT" not in labels),
            "non_letta": "UNREAD" in labels,
        })

    return email_lista


def leggi_email_non_lette(username: str = "admin", limite: int = 5) -> list[dict]:
    """Scarica solo le email in arrivo non ancora lette dell'utente."""
    tutte = leggi_tutte_le_email(username=username, limite=limite * 2)
    return [e for e in tutte if e["in_arrivo"] and e["non_letta"]][:limite]


def invia_email(
    destinatario: str,
    oggetto: str,
    corpo: str,
    username: str = "admin",
    allegati: list[str] | None = None,
) -> str:
    """
    Invia un'email via Gmail applicando:
    1. Output DLP fail-closed su oggetto e corpo (prima di contattare Gmail).
    2. Sandbox rigorosa sugli allegati (ammessi solo file dentro docs/).
    """
    check_dlp = ispeziona_output_dlp(f"{oggetto}\n\n{corpo}", destinatario=destinatario)
    if not check_dlp["sicuro"]:
        raise PermissionError(
            f"🛡️ [OUTPUT DLP - INVIO BLOCCATO] Rilevati dati sensibili in uscita verso '{destinatario}': "
            f"{', '.join(check_dlp['violazioni'])}."
        )

    allegati_sicuri: list[str] = []
    if allegati:
        for path in allegati:
            if not path:
                continue
            path_verificato = risolvi_percorso_sicuro_docs(path)
            if not path_verificato:
                raise PermissionError(
                    f"🛡️ [SANDBOX - ALLEGATO BLOCCATO] Il file '{path}' non è autorizzato o è fuori dalla cartella docs/."
                )
            allegati_sicuri.append(path_verificato)

    service = _ottieni_servizio_gmail(username)

    if allegati_sicuri:
        msg = MIMEMultipart()
        msg.attach(MIMEText(corpo, "plain", "utf-8"))
        for path in allegati_sicuri:
            ctype, _ = mimetypes.guess_type(path)
            maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
            with open(path, "rb") as f:
                part = MIMEBase(maintype, subtype)
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition",
                "attachment",
                filename=os.path.basename(path),
            )
            msg.attach(part)
    else:
        msg = MIMEText(corpo, "plain", "utf-8")

    msg["to"] = destinatario
    msg["subject"] = oggetto

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    inviata = service.users().messages().send(userId="me", body={"raw": raw}).execute()
    extra = f" con {len(allegati_sicuri)} allegato/i" if allegati_sicuri else ""
    return f"Email inviata{extra} (ID: {inviata.get('id')})"


def invia_email_protetta(
    destinatario: str,
    oggetto: str,
    corpo: str,
    *,
    user: CurrentUser,
    agent_name: str = "Commerciale",
    allegati: list[str] | None = None,
    approved: bool = False,
) -> str:
    """Variante di invia_email governata da PolicyEngine + PolicyPEP + Output DLP + sandbox docs/."""
    params = {
        "destinatario": destinatario,
        "oggetto": oggetto,
        "corpo": corpo,
        "username": user.username,
        "allegati": allegati,
    }
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="gmail_send_email",
        action_type="external_send",
        tool_fn=lambda **kw: invia_email(
            destinatario=kw["destinatario"],
            oggetto=kw["oggetto"],
            corpo=kw["corpo"],
            username=kw.get("username", user.username),
            allegati=kw.get("allegati"),
        ),
        params=params,
        approved=approved,
    )


def segna_email_come_letta(msg_id: str, username: str = "admin") -> bool:
    """Rimuove l'etichetta UNREAD su Gmail per evitare doppie elaborazioni."""
    service = _ottieni_servizio_gmail(username)
    service.users().messages().modify(
        userId="me", id=msg_id, body={"removeLabelIds": ["UNREAD"]}
    ).execute()
    return True


def elimina_email(msg_id: str, username: str = "admin") -> bool:
    """Sposta l'email nel cestino di Gmail."""
    service = _ottieni_servizio_gmail(username)
    service.users().messages().trash(userId="me", id=msg_id).execute()
    return True