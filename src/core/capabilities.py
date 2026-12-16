from __future__ import annotations

import re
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
        "tools_operatore": ["leggi_catalogo", "calcola_preventivo", "bozza_email", "config_catalogo_import"],
        "tools_manager": ["leggi_catalogo", "calcola_preventivo", "bozza_email", "gestisci_catalogo", "config_catalogo_import", "approva_invio_email", "genera_licenze", "carica_documento"],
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
        "tools_manager": ["leggi_audit", "export_audit", "leggi_policy_matrix", "config_policy_import", "revoca_sessione", "sblocca_account", "carica_documento"],
    },
}

ADMIN_EXTRA = {
    "modules": ["admin_panel", "policy_editor", "users_roles_admin", "documenti", "verbali"],
    "widgets": ["panoramica_aziendale", "stato_sicurezza_live"],
    "tools": [
        "modifica_policy_matrix",
        "gestisci_utenti_ruoli",
        "approva_dual_approval",
        "elimina_record",
        "carica_documento",
        "config_catalogo_import",
        "config_policy_import",
        "config_users_import",
    ],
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


# ==============================================================================
# INTERNAL CHAT RBAC SCOPE & AGENT ALLOWLIST
# ==============================================================================
AGENT_REQUIRED_MODULES: dict[str, frozenset[str]] = {
    "AGENTE_SICUREZZA": frozenset({"security_siem", "security_sessions"}),
    "AGENTE_CONTABILITA": frozenset({"fatture"}),
    "AGENTE_SUPPORTO": frozenset({"ticket"}),
    "AGENTE_COMMERCIALE": frozenset({"catalogo", "fatture", "chat_ai"}),
    "AGENTE_COMPLIANCE": frozenset({"policy_view", "security_siem", "fatture", "catalogo"}),
    "AGENTE_SEGRETERIA": frozenset({"agenda", "inbox", "verbali"}),
    "AGENTE_OPERATIVO": frozenset({"verbali", "chat_ai"}),
}

HITL_ACTION_REQUIRED_MODULES: dict[str, frozenset[str]] = {
    "TICKET": frozenset({"ticket"}),
    "FATTURA": frozenset({"fatture"}),
    "CATALOGO": frozenset({"catalogo"}),
    "EMAIL": frozenset({"inbox", "catalogo", "agenda", "ticket"}),
    "RIUNIONE": frozenset({"agenda", "verbali"}),
}

CHAT_RESTRICTED_DOMAINS: tuple[dict[str, object], ...] = (
    {
        "id": "security_siem",
        "label": "Sicurezza & Mini-SIEM (SOC)",
        "required_modules": frozenset({"security_siem", "security_sessions"}),
        "pattern": re.compile(
            r"\b(?:"
            r"mini-?siem|siem|soc|lockout|"
            r"audit\s+(?:log|sicurezza|soc)|"
            r"eventi\s+(?:di\s+)?sicurezza|"
            r"(?:stato|postura)\s+(?:della\s+|di\s+)?sicurezza|"
            r"account\s+bloccati|"
            r"sessioni\s+(?:jwt|attive)|"
            r"revoca\s+session\w*|"
            r"violazioni\s+dlp|"
            r"(?:alert|telemetria)\s+soc"
            r")\b",
            re.IGNORECASE,
        ),
    },
    {
        "id": "policy_compliance",
        "label": "Policy Matrix & Governance PDP",
        "required_modules": frozenset({"policy_view", "security_siem"}),
        "pattern": re.compile(
            r"\b(?:"
            r"policy\s+matrix|"
            r"matrice\s+(?:dei\s+)?permessi|"
            r"(?:regole|soglie)\s+pdp|"
            r"(?:audit|rischi)\s+gdpr"
            r")\b",
            re.IGNORECASE,
        ),
    },
    {
        "id": "users_admin",
        "label": "Amministrazione Utenti & Ruoli",
        "required_modules": frozenset({"users_roles_admin"}),
        "pattern": re.compile(
            r"\b(?:"
            r"gestione\s+utenti|"
            r"ruoli\s+multipli|"
            r"(?:elenco|lista)\s+utenti|"
            r"(?:crea|elimina)\s+(?:utente|dipendente)"
            r")\b",
            re.IGNORECASE,
        ),
    },
    {
        "id": "billing_finance",
        "label": "Amministrazione, Fatture & Bilancio",
        "required_modules": frozenset({"fatture"}),
        "pattern": re.compile(
            r"\b(?:"
            r"fattur\w*|bilanci\w*|incass\w*|contabil\w*|"
            r"flusso\s+di\s+cassa|"
            r"saldo\s+(?:cassa|netto)|"
            r"entrate\s+e\s+uscite|"
            r"debiti\s+fornitori|"
            r"crediti\s+clienti|"
            r"registra\s+pagamento"
            r")\b",
            re.IGNORECASE,
        ),
    },
    {
        "id": "support_tickets",
        "label": "Assistenza Tecnica & Ticket",
        "required_modules": frozenset({"ticket"}),
        "pattern": re.compile(
            r"\b(?:"
            r"tickets?|"
            r"segnalazioni\s+tecniche|"
            r"coda\s+ticket|"
            r"sla\s+assistenza|"
            r"assistenza\s+tecnica\s+aperta"
            r")\b",
            re.IGNORECASE,
        ),
    },
)


def ottieni_moduli_utente(user: Optional[CurrentUser]) -> set[str]:
    """Return the exact set of authorized UI/chat modules for `user` (fail-closed when None)."""
    if user is None:
        return set()
    caps = calcola_capabilities(user)
    return set(caps.get("modules") or [])


def ottieni_agenti_autorizzati_utente(user: Optional[CurrentUser]) -> set[str]:
    """Return the subset of specialist agents that `user` is authorized to invoke."""
    if user is None:
        return {"AGENTE_OPERATIVO"}
    if user.is_admin:
        return set(AGENT_REQUIRED_MODULES.keys())

    allowed_modules = ottieni_moduli_utente(user)
    allowed: set[str] = set()
    for agent_name, req_mods in AGENT_REQUIRED_MODULES.items():
        if allowed_modules & req_mods:
            allowed.add(agent_name)
    return allowed or {"AGENTE_OPERATIVO"}


def ottieni_tipi_hitl_autorizzati(user: Optional[CurrentUser]) -> list[str]:
    """Return the HITL action types (`TICKET`, `FATTURA`, etc.) allowed for `user`."""
    if user is None:
        return []
    if user.is_admin:
        return list(HITL_ACTION_REQUIRED_MODULES.keys())
    allowed_modules = ottieni_moduli_utente(user)
    return [
        action_type
        for action_type, req_mods in HITL_ACTION_REQUIRED_MODULES.items()
        if allowed_modules & req_mods
    ]


def verifica_competenza_chat(user: Optional[CurrentUser], testo: str) -> tuple[bool, list[str], list[str]]:
    """
    Verify whether an employee's internal chat query falls within their authorized RBAC scope.
    Returns `(authorized, denied_area_labels, user_active_departments)`.
    """
    if user is None:
        return False, ["Sessione non autenticata"], []

    caps = calcola_capabilities(user)
    reparti = list(caps.get("reparti_attivi") or ([user.reparto] if user.reparto else []))
    if user.is_admin:
        return True, [], reparti

    allowed_modules = set(caps.get("modules") or [])
    txt = (testo or "").strip().lower()
    if not txt:
        return True, [], reparti

    denied_labels: list[str] = []
    for domain in CHAT_RESTRICTED_DOMAINS:
        req_mods: frozenset[str] = domain["required_modules"]  # type: ignore[assignment]
        if allowed_modules & req_mods:
            continue
        pattern: re.Pattern[str] = domain["pattern"]  # type: ignore[assignment]
        if pattern.search(txt):
            denied_labels.append(str(domain["label"]))

    return (len(denied_labels) == 0), denied_labels, reparti


def formatta_rifiuto_competenza_chat(
    user: CurrentUser,
    aree_negate: list[str],
    reparti_attivi: list[str],
) -> str:
    """Build a clear Italian RBAC scope denial response for internal employee chat."""
    aree_str = ", ".join(aree_negate)
    reparti_str = ", ".join(reparti_attivi) if reparti_attivi else (user.reparto or "Generale")
    return (
        f"🚫 **Accesso non autorizzato per area di competenza**\n\n"
        f"Il tuo profilo (`{user.username}` · ruolo **{user.ruolo}**, reparti **{reparti_str}**) "
        f"non dispone dei permessi per consultare o operare sulle aree richieste: **{aree_str}**.\n\n"
        f"Posso invece assisterti su tutto ciò che rientra nelle tue aree abilitate "
        f"(**{reparti_str}**, documenti autorizzati della tua Knowledge Base e verbali assegnati)."
    )