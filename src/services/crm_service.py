"""Customer CRM business service: validated profile updates and historical ticket/invoice import."""

from __future__ import annotations

from src.api.deps import enforce_semantic_firewall
from src.core.db import aggiorna_profilo_crm, lista_clienti_crm, lista_tutti_ticket
from src.tools.billing_tools import ottieni_tutte_le_fatture


def save_crm_profile(
    email_cliente: str,
    ragione_sociale: str | None,
    tier_cliente: str,
    nota_aggiuntiva: str | None,
    username: str,
) -> str:
    """Validate email and firewall content, then upsert a customer CRM profile."""
    email = (email_cliente or "").strip().lower()
    if "@" not in email:
        raise ValueError("Inserisci un indirizzo email cliente valido.")

    company_name = (ragione_sociale or "").strip() or None
    note = (nota_aggiuntiva or "").strip() or None
    combined = "\n".join(filter(None, [company_name, note]))
    if combined:
        enforce_semantic_firewall(
            combined,
            context=f"aggiornamento_crm ({username})",
            error_prefix="Contenuto CRM bloccato dal Semantic Firewall",
        )

    aggiorna_profilo_crm(
        email_cliente=email,
        ragione_sociale=company_name,
        tier_cliente=(tier_cliente or "STANDARD").strip().upper(),
        nota_aggiuntiva=note,
    )
    return email


def import_crm_from_history() -> int:
    """Import distinct customer emails from existing support tickets and invoices into the CRM registry."""
    existing = {c["email_cliente"].strip().lower() for c in lista_clienti_crm(limite=500)}
    imported = 0

    for ticket in lista_tutti_ticket():
        email = (ticket.get("email_cliente") or "").strip().lower()
        if "@" in email and email not in existing:
            aggiorna_profilo_crm(
                email_cliente=email,
                tier_cliente="STANDARD",
                nota_aggiuntiva=f"Importato automaticamente da ticket {ticket.get('codice_ticket', '')}.",
            )
            existing.add(email)
            imported += 1

    for invoice in ottieni_tutte_le_fatture():
        email = (invoice.get("email_cliente") or "").strip().lower()
        if "@" in email and email not in existing:
            aggiorna_profilo_crm(
                email_cliente=email,
                tier_cliente="PRO" if float(invoice.get("importo") or 0) >= 1000 else "STANDARD",
                nota_aggiuntiva=f"Importato automaticamente da fattura {invoice.get('numero_fattura', '')}.",
            )
            existing.add(email)
            imported += 1

    return imported
