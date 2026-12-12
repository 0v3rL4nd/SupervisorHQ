from __future__ import annotations

from typing import Any

from src.core.config import INTERNAL_EMAIL_DOMAINS
from src.core.db.security_repo import lista_policy_rules_db


def _current_invoice_threshold() -> float:
    """Read dynamic invoice auto-approval threshold from policy_rules, falling back to 1000.0 EUR."""
    try:
        for rule in lista_policy_rules_db():
            if rule.get("tool_name") == "invoice_create_or_update" and rule.get("max_auto_amount") is not None:
                return float(rule["max_auto_amount"])
    except Exception:
        pass
    return 1000.0


def calculate_action_risk(action_type: str, payload: dict | None = None) -> dict[str, Any]:
    """
    Compute operational risk level for a meeting-minutes HITL action and determine
    whether motivated dual confirmation is required.
    """
    tp = (action_type or "").strip().upper()
    p = payload or {}
    reasons: list[str] = []
    level = "BASSO"
    requires_dual = False

    if tp == "FATTURA":
        op = str(p.get("azione") or "EMETTI").upper()
        amount = float(p.get("importo") or 0.0)
        threshold = _current_invoice_threshold()
        if op == "ELIMINA":
            level = "ALTO"
            requires_dual = True
            reasons.append("Eliminazione permanente di un documento contabile.")
        elif amount > threshold:
            level = "ALTO"
            requires_dual = True
            reasons.append(f"Importo ({amount:.2f} €) superiore alla soglia di {threshold:.2f} €.")
        else:
            level = "MEDIO"
            reasons.append("Operazione contabile entro la soglia standard.")

    elif tp == "CATALOGO":
        op = str(p.get("azione") or "CREA").upper()
        if op == "ELIMINA":
            level = "ALTO"
            requires_dual = True
            reasons.append("Rimozione definitiva di una soluzione dal catalogo pubblico.")
        else:
            level = "MEDIO"
            reasons.append("Modifica al catalogo commerciale.")

    elif tp == "EMAIL":
        dest = str(p.get("destinatario") or "").strip().lower()
        attachment = p.get("allegato_nome") or p.get("allegato_percorso")
        is_external = "@" in dest and not dest.endswith(tuple(INTERNAL_EMAIL_DOMAINS))
        if attachment or is_external:
            level = "ALTO"
            requires_dual = True
            if is_external:
                reasons.append(f"Invio verso destinatario esterno ({dest}).")
            if attachment:
                reasons.append(f"Invio con allegato ({attachment}).")
        else:
            level = "MEDIO"
            reasons.append("Comunicazione email interna.")

    elif tp in {"RIUNIONE", "TICKET", "ACTION_ITEM"}:
        level = "MEDIO"
        reasons.append("Operazione su agenda/operatività con impatto esterno o di team.")

    else:
        level = "BASSO"
        reasons.append("Consultazione documentale in sola lettura.")

    return {
        "livello": level,
        "richiede_doppia_conferma": requires_dual,
        "motivi": reasons,
    }


# Backward-compatible alias
calcola_rischio_azione = calculate_action_risk
