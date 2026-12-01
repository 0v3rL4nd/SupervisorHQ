from __future__ import annotations

from datetime import datetime
import os
import re

from fpdf import FPDF

from src.core.auth import CurrentUser
from src.core.database import registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMP_DIR = os.path.realpath(os.path.join(BASE_DIR, "temp_invoices"))
os.makedirs(TEMP_DIR, exist_ok=True)

_PDF_POLICY = PolicyEngine()


def _nome_file_sicuro(numero_fattura: str) -> str:
    base = os.path.basename((numero_fattura or "documento").strip())
    pulito = re.sub(r"[^A-Za-z0-9._-]+", "_", base.replace("/", "_")).strip("_") or "documento"
    return f"Ricevuta_{pulito}.pdf"


def genera_ricevuta_pdf(
    numero_fattura: str,
    email_cliente: str,
    importo: float,
    codici: list[str],
) -> str:
    """Genera un PDF con la ricevuta d'acquisto e i codici di attivazione. Ritorna il path del file."""
    pdf = FPDF()
    pdf.add_page()

    pdf.set_font("helvetica", "B", 18)
    pdf.set_text_color(123, 44, 191)
    pdf.cell(0, 10, "SUPERVISOR HQ - ENTERPRISE SOFTWARE", new_x="LMARGIN", new_y="NEXT", align="C")

    pdf.set_font("helvetica", "I", 10)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(0, 10, "Ricevuta di Acquisto Digitale", new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.line(10, 30, 200, 30)
    pdf.ln(10)

    pdf.set_font("helvetica", "", 12)
    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 8, f"Data Transazione: {datetime.now().strftime('%d/%m/%Y %H:%M')}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"Cliente: {email_cliente}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"Documento Riferimento: {numero_fattura}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"Importo Totale Saldato: EUR {float(importo):.2f}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(10)

    pdf.set_font("helvetica", "B", 14)
    pdf.set_text_color(123, 44, 191)
    pdf.cell(0, 10, "I TUOI CODICI DI ATTIVAZIONE (PRODUCT KEYS)", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("courier", "B", 12)
    pdf.set_text_color(0, 0, 0)

    for index, codice in enumerate(codici):
        pdf.cell(10, 10, f"{index + 1}.", border=0)
        pdf.cell(0, 10, str(codice), border=1, new_x="LMARGIN", new_y="NEXT", align="C", fill=False)
        pdf.ln(2)

    pdf.ln(10)
    pdf.set_font("helvetica", "I", 9)
    pdf.set_text_color(150, 150, 150)
    pdf.cell(
        0,
        10,
        "Grazie per aver scelto SupervisorHQ. Per supporto: it-support@tua-azienda.com",
        new_x="LMARGIN",
        new_y="NEXT",
        align="C",
    )

    file_name = _nome_file_sicuro(numero_fattura)
    file_path = os.path.realpath(os.path.join(TEMP_DIR, file_name))
    if os.path.commonpath([TEMP_DIR, file_path]) != TEMP_DIR:
        raise PermissionError("Percorso di output PDF fuori dalla cartella temp_invoices.")

    pdf.output(file_path)
    return file_path


def genera_ricevuta_pdf_protetta(
    numero_fattura: str,
    email_cliente: str,
    importo: float,
    codici: list[str],
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
    approved: bool = False,
) -> str:
    """Genera la ricevuta PDF applicando PolicyEngine + PolicyPEP e restituisce il percorso locale."""
    params = {
        "numero_fattura": numero_fattura,
        "email_cliente": email_cliente,
        "importo": float(importo),
        "codici": list(codici),
    }
    dec = _PDF_POLICY.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name="docs_write",
            action_type="create",
            params=params,
            delegation_chain=[agent_name],
        )
    )
    eff_approved = True if dec.autonomy_level == AutonomyLevel.AUTO_EXECUTE else approved
    return execute_with_policy(
        engine=_PDF_POLICY,
        user=user,
        agent_name=agent_name,
        tool_name="docs_write",
        action_type="create",
        tool_fn=lambda **kw: genera_ricevuta_pdf(
            kw["numero_fattura"],
            kw["email_cliente"],
            kw["importo"],
            kw["codici"],
        ),
        params=params,
        approved=eff_approved,
        apply_dlp=False,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )