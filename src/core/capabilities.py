from __future__ import annotations

from typing import Iterable, Optional
from fastapi import Depends, HTTPException, Request, status

from src.core.auth import CurrentUser, RoleAssignment, normalizza_ruolo
from src.core.db import users as users_repo
from src.core.security import estrai_payload_token, get_current_username


def build_current_user(username: str, jti: str = "") -> CurrentUser:
    """Reconstruct CurrentUser from SQLite with all (role, department) assignments and JWT jti."""
    dip = users_repo.ottieni_dipendente(username) or {}
    ruolo_primario = normalizza_ruolo(dip.get("ruolo"))
    reparto_primario = str(dip.get("reparto") or "Generale").strip() or "Generale"
    raw_ass = users_repo.ottieni_assegnazioni_dipendente(username)
    if not raw_ass and dip:
        raw_ass = [{"ruolo": ruolo_primario, "reparto": reparto_primario}]
    assegnazioni = [
        RoleAssignment(ruolo=normalizza_ruolo(a["ruolo"]), reparto=a["reparto"])
        for a in raw_ass
    ]
    return CurrentUser(
        username=username,
        ruolo=ruolo_primario,
        reparto=reparto_primario,
        jti=jti,
        assegnazioni=assegnazioni,
    )


def get_current_employee(
    request: Request,
    payload: Optional[dict] = Depends(estrai_payload_token),
) -> CurrentUser:
    """Base FastAPI dependency: any authenticated employee (also supports get_current_username override in tests)."""
    if payload is not None:
        return build_current_user(username=str(payload["sub"]), jti=str(payload.get("jti") or ""))

    override_fn = request.app.dependency_overrides.get(get_current_username)
    if callable(override_fn):
        return build_current_user(username=str(override_fn()), jti="test-override")

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticazione richiesta.")


def require_admin():
    """Dependency FastAPI: accesso consentito esclusivamente al ruolo 'admin'."""
    def _checker(user: CurrentUser = Depends(get_current_employee)) -> CurrentUser:
        if not user.is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accesso riservato agli amministratori.",
            )
        return user
    return _checker


def require_department(*reparti_ammessi: str, ruoli_ammessi: set[str] | None = None):
    """
    Dependency FastAPI per proteggere gli endpoint per reparto e livello di ruolo.
    L'admin ha sempre visibilità e accesso globali.
    """
    reparti_norm = {r.strip().lower() for r in reparti_ammessi}

    def _checker(user: CurrentUser = Depends(get_current_employee)) -> CurrentUser:
        if user.is_admin:
            return user
        for a in user.tutte_le_assegnazioni():
            if a.reparto.strip().lower() in reparti_norm:
                if ruoli_ammessi is None or a.ruolo in ruoli_ammessi:
                    return user
        ruoli_msg = f" con ruolo {sorted(ruoli_ammessi)}" if ruoli_ammessi else ""
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permessi insufficienti: richiesto reparto {sorted(reparti_ammessi)}{ruoli_msg}.",
        )

    return _checker


def require_any_manager():
    """FastAPI dependency allowing any department manager or global admin."""
    def _checker(user: CurrentUser = Depends(get_current_employee)) -> CurrentUser:
        if user.is_admin or any(a.ruolo == "manager" for a in user.tutte_le_assegnazioni()):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permessi insufficienti: richiesto ruolo manager di reparto o amministratore.",
        )

    return _checker


# Moduli trasversali visibili a tutti i dipendenti autenticati
BASE_EMPLOYEE_MODULES: list[str] = ["documenti", "verbali", "chat_ai"]

DEPARTMENT_CATALOG: dict[str, dict] = {
    "Amministrazione": {
        "label": "Amministrazione & Contabilità",
        "modules": ["fatture", "documenti", "verbali", "chat_ai"],
        "widgets": ["kpi_fatturato", "soglia_dual_approval", "ultime_ricevute"],
        "tools_operatore": ["leggi_fatture", "genera_pdf_ricevuta"],
        "tools_manager": ["leggi_fatture", "genera_pdf_ricevuta", "emetti_fattura", "aggiorna_fattura", "registra_pagamento", "carica_documento"],
    },
    "Contabilità": {
        "label": "Amministrazione & Contabilità",
        "modules": ["fatture", "documenti", "verbali", "chat_ai"],
        "widgets": ["kpi_fatturato", "soglia_dual_approval", "ultime_ricevute"],
        "tools_operatore": ["leggi_fatture", "genera_pdf_ricevuta"],
        "tools_manager": ["leggi_fatture", "genera_pdf_ricevuta", "emetti_fattura", "aggiorna_fattura", "registra_pagamento", "carica_documento"],
    },
    "Commerciale": {
        "label": "Commerciale & Vendite",
        "modules": ["catalogo", "documenti", "inbox", "preventivi", "verbali", "chat_ai"],
        "widgets": ["pipeline_commerciale", "preventivi_recenti", "top_soluzioni"],
        "tools_operatore": ["leggi_catalogo", "calcola_preventivo", "bozza_email"],
        "tools_manager": ["leggi_catalogo", "calcola_preventivo", "bozza_email", "gestisci_catalogo", "approva_invio_email", "genera_licenze", "carica_documento"],
    },
    "Assistenza Tecnica": {
        "label": "Assistenza Tecnica",
        "modules": ["ticket", "documenti", "kb", "inbox", "verbali", "chat_ai"],
        "widgets": ["ticket_per_priorita", "sla_risoluzione", "ticket_assegnati"],
        "tools_operatore": ["gestisci_ticket", "bozza_risoluzione_ai", "ricerca_kb"],
        "tools_manager": ["gestisci_ticket", "bozza_risoluzione_ai", "ricerca_kb", "approva_risoluzione_ticket", "indicizza_kb", "carica_documento"],
    },
    "Segreteria": {
        "label": "Segreteria & Agenda",
        "modules": ["inbox", "documenti", "agenda", "verbali", "chat_ai"],
        "widgets": ["agenda_giornaliera", "email_da_smistare", "azioni_in_attesa"],
        "tools_operatore": ["leggi_inbox", "verifica_slot", "carica_verbale"],
        "tools_manager": ["leggi_inbox", "verifica_slot", "carica_verbale", "approva_invio_email", "prenota_appuntamento", "carica_documento"],
    },
    "Sicurezza": {
        "label": "Sicurezza & SOC",
        "modules": ["security_siem", "documenti", "security_alerts", "security_sessions", "policy_view", "kb", "verbali", "chat_ai"],
        "widgets": ["blocchi_firewall", "incidenti_dlp", "account_bloccati", "coda_dual_approval"],
        "tools_operatore": ["leggi_audit", "export_audit", "leggi_policy_matrix"],
        "tools_manager": ["leggi_audit", "export_audit", "leggi_policy_matrix", "revoca_sessione", "sblocca_account", "carica_documento"],
    },
}

ADMIN_EXTRA = {
    "modules": ["admin_panel", "policy_editor", "users_roles_admin", "documenti", "verbali"],
    "widgets": ["panoramica_aziendale", "stato_sicurezza_live"],
    "tools": ["modifica_policy_matrix", "gestisci_utenti_ruoli", "approva_dual_approval", "elimina_record", "carica_documento"],
}


def calcola_capabilities(user: CurrentUser) -> dict:
    """Calcola l'unione deduplicata di moduli, widget e tool per tutte le assegnazioni dell'utente."""
    assegnazioni = user.tutte_le_assegnazioni()
    modules: list[str] = list(BASE_EMPLOYEE_MODULES)
    widgets: list[str] = []
    tools: list[str] = []
    reparti_attivi: list[str] = []

    def _extend_unique(target: list[str], items: Iterable[str]) -> None:
        for item in items:
            if item not in target:
                target.append(item)

    if user.is_admin:
        for dept_name, cfg in DEPARTMENT_CATALOG.items():
            if dept_name == "Contabilità":
                continue
            reparti_attivi.append(dept_name)
            _extend_unique(modules, cfg["modules"])
            _extend_unique(tools, cfg["tools_manager"])
        _extend_unique(modules, ADMIN_EXTRA["modules"])
        _extend_unique(widgets, ADMIN_EXTRA["widgets"])
        _extend_unique(tools, ADMIN_EXTRA["tools"])
    else:
        for a in assegnazioni:
            cfg = DEPARTMENT_CATALOG.get(a.reparto)
            if not cfg:
                continue
            if a.reparto not in reparti_attivi:
                reparti_attivi.append(a.reparto)
            _extend_unique(modules, cfg["modules"])
            _extend_unique(widgets, cfg["widgets"])
            dept_tools = cfg["tools_manager"] if a.ruolo == "manager" else cfg["tools_operatore"]
            _extend_unique(tools, dept_tools)
            if a.ruolo == "manager":
                _extend_unique(widgets, [f"kpi_team_{a.reparto.lower().replace(' ', '_')}"])

    return {
        "username": user.username,
        "is_admin": user.is_admin,
        "ruolo_primario": user.ruolo,
        "reparto_primario": user.reparto,
        "assegnazioni": [a.model_dump() for a in assegnazioni],
        "reparti_attivi": reparti_attivi,
        "modules": modules,
        "widgets": widgets,
        "tools": tools,
    }