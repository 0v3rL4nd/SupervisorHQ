from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel

from src.core.auth import CurrentUser
from src.core.config import INTERNAL_EMAIL_DOMAINS, normalize_role


class AutonomyLevel(str, Enum):
    """Livelli di autonomia operativa applicati dal Policy Enforcement Point (PEP)."""
    DENY = "DENY"
    AUTO_EXECUTE = "AUTO_EXECUTE"
    SINGLE_APPROVAL = "SINGLE_APPROVAL"
    DUAL_APPROVAL = "DUAL_APPROVAL"


class PolicyRequest(BaseModel):
    """Richiesta di autorizzazione valutata dal PDP prima dell'esecuzione di un tool."""
    user: CurrentUser
    agent_name: str
    tool_name: str
    action_type: str  # "read", "create", "update", "delete", "external_send", "commit"
    params: Dict[str, Any] = {}
    delegation_chain: List[str] = []


class PolicyDecision(BaseModel):
    """Esito deterministico restituito dal PDP."""
    allowed: bool
    autonomy_level: AutonomyLevel
    risk_score: str  # "BASSO", "MEDIO", "ALTO", "CRITICO"
    reason: str
    matched_rule: str


@dataclass(frozen=True)
class ToolPolicyRule:
    """Regola di autorizzazione per singolo tool nella Policy Matrix."""
    tool_name: str
    allowed_roles: Set[str]
    allowed_agents: Set[str]
    allowed_departments: Optional[Set[str]] = None
    base_autonomy: AutonomyLevel = AutonomyLevel.SINGLE_APPROVAL
    max_auto_amount: Optional[float] = None


# Matrice di autorizzazione di fabbrica (seed iniziale e fallback)
POLICY_MATRIX: Dict[str, ToolPolicyRule] = {
    "calendar_read_freebusy": ToolPolicyRule(
        tool_name="calendar_read_freebusy",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Agenda", "AGENTE_SEGRETERIA", "AGENTE_OPERATIVO", "minutes_agent", "Supervisor", "SUPERVISOR"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "calendar_create_event": ToolPolicyRule(
        tool_name="calendar_create_event",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Agenda", "AGENTE_SEGRETERIA", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "gmail_send_email": ToolPolicyRule(
        tool_name="gmail_send_email",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Commerciale", "Supporto", "AGENTE_COMMERCIALE", "AGENTE_SUPPORTO", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "docs_read": ToolPolicyRule(
        tool_name="docs_read",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={
            "Documenti", "Supporto", "Commerciale", "Contabilita",
            "AGENTE_COMPLIANCE", "AGENTE_OPERATIVO", "minutes_agent", "Supervisor", "SUPERVISOR",
        },
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "docs_write": ToolPolicyRule(
        tool_name="docs_write",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Documenti", "Commerciale", "Contabilita", "AGENTE_COMMERCIALE", "AGENTE_CONTABILITA", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "ticket_create": ToolPolicyRule(
        tool_name="ticket_create",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supporto", "AGENTE_SUPPORTO", "ticket_resolution_agent", "minutes_agent"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "ticket_update": ToolPolicyRule(
        tool_name="ticket_update",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supporto", "AGENTE_SUPPORTO", "AGENTE_OPERATIVO", "ticket_resolution_agent", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "invoice_create_or_update": ToolPolicyRule(
        tool_name="invoice_create_or_update",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Contabilita", "AGENTE_CONTABILITA", "minutes_agent"},
        allowed_departments={"Amministrazione", "Contabilità", "Direzione", "Generale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
        max_auto_amount=1000.0,
    ),
    "record_delete": ToolPolicyRule(
        tool_name="record_delete",
        allowed_roles={"admin"},
        allowed_agents={"minutes_agent", "Catalogo", "Contabilita", "AGENTE_CONTABILITA", "Agenda", "AGENTE_SEGRETERIA"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    "kb_search_rbac": ToolPolicyRule(
        tool_name="kb_search_rbac",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={
            "Supervisor", "SUPERVISOR", "Documenti", "Supporto", "Commerciale", "Contabilita",
            "AGENTE_SICUREZZA", "AGENTE_COMPLIANCE", "AGENTE_OPERATIVO", "minutes_agent",
        },
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "kb_index_document": ToolPolicyRule(
        tool_name="kb_index_document",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Documenti", "minutes_agent", "Supervisor", "SUPERVISOR"},
        allowed_departments={"Direzione", "Amministrazione", "Contabilità", "Assistenza Tecnica", "Commerciale", "Sicurezza", "Generale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "kb_delete_document": ToolPolicyRule(
        tool_name="kb_delete_document",
        allowed_roles={"admin"},
        allowed_agents={"Documenti", "Supervisor", "SUPERVISOR"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    "security_audit_read": ToolPolicyRule(
        tool_name="security_audit_read",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Sicurezza", "AGENTE_SICUREZZA", "AGENTE_COMPLIANCE", "Supervisor", "SUPERVISOR"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "security_session_revoke": ToolPolicyRule(
        tool_name="security_session_revoke",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Sicurezza", "AGENTE_SICUREZZA", "Supervisor", "SUPERVISOR"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "security_account_unlock": ToolPolicyRule(
        tool_name="security_account_unlock",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Sicurezza", "AGENTE_SICUREZZA", "Supervisor", "SUPERVISOR"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "policy_matrix_write": ToolPolicyRule(
        tool_name="policy_matrix_write",
        allowed_roles={"admin"},
        allowed_agents={"Supervisor", "SUPERVISOR", "Sicurezza", "AGENTE_SICUREZZA"},
        allowed_departments={"Direzione", "Sicurezza"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    "config_as_code_apply": ToolPolicyRule(
        tool_name="config_as_code_apply",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"ConfigAsCode", "AGENTE_CONFIG", "Supervisor", "SUPERVISOR", "Sicurezza", "AGENTE_SICUREZZA"},
        allowed_departments={"Direzione", "Sicurezza", "Commerciale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "config_as_code_rollback": ToolPolicyRule(
        tool_name="config_as_code_rollback",
        allowed_roles={"admin", "manager"},
        allowed_agents={"ConfigAsCode", "AGENTE_CONFIG", "Supervisor", "SUPERVISOR", "Sicurezza", "AGENTE_SICUREZZA"},
        allowed_departments={"Direzione", "Sicurezza", "Commerciale"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    "compliance_check": ToolPolicyRule(
        tool_name="compliance_check",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"AGENTE_COMPLIANCE", "AGENTE_SICUREZZA", "Supervisor", "SUPERVISOR"},
        allowed_departments=None,
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "cross_team_coordinate": ToolPolicyRule(
        tool_name="cross_team_coordinate",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"AGENTE_OPERATIVO", "AGENTE_SEGRETERIA", "Supervisor", "SUPERVISOR"},
        allowed_departments=None,
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
}

_POLICY_CACHE_KEY: Optional[tuple[str, int]] = None
_POLICY_CACHE_RULES: Optional[Dict[str, ToolPolicyRule]] = None


def invalidate_policy_cache() -> None:
    """Clear the in-memory policy rule cache."""
    global _POLICY_CACHE_KEY, _POLICY_CACHE_RULES
    _POLICY_CACHE_KEY = None
    _POLICY_CACHE_RULES = None


def sincronizza_policy_matrix_db() -> list[dict[str, Any]]:
    """
    Assicura che tutte le regole di POLICY_MATRIX siano censite su SQLite.
    Non sovrascrive eventuali modifiche già salvate dall'Admin.
    """
    from src.core.db import lista_policy_rules_db, salva_policy_rule_db

    esistenti = {r["tool_name"]: r for r in lista_policy_rules_db()}
    for tool_name, rule in POLICY_MATRIX.items():
        if tool_name not in esistenti:
            salva_policy_rule_db(
                tool_name=rule.tool_name,
                allowed_roles=sorted(rule.allowed_roles),
                allowed_agents=sorted(rule.allowed_agents),
                allowed_departments=sorted(rule.allowed_departments) if rule.allowed_departments is not None else None,
                base_autonomy=rule.base_autonomy.value,
                max_auto_amount=rule.max_auto_amount,
                updated_by="default_seed",
            )
    invalidate_policy_cache()
    return lista_policy_rules_db()


def reset_policy_matrix_db(username: str = "admin") -> list[dict[str, Any]]:
    """Ripristina tutte le regole della Policy Matrix ai valori di default."""
    from src.core.db import lista_policy_rules_db, salva_policy_rule_db, svuota_policy_rules_db

    svuota_policy_rules_db()
    for tool_name, rule in POLICY_MATRIX.items():
        salva_policy_rule_db(
            tool_name=rule.tool_name,
            allowed_roles=sorted(rule.allowed_roles),
            allowed_agents=sorted(rule.allowed_agents),
            allowed_departments=sorted(rule.allowed_departments) if rule.allowed_departments is not None else None,
            base_autonomy=rule.base_autonomy.value,
            max_auto_amount=rule.max_auto_amount,
            updated_by=f"reset:{username}",
        )
    invalidate_policy_cache()
    return lista_policy_rules_db()


def carica_regole_effettive() -> Dict[str, ToolPolicyRule]:
    """Load effective Policy Matrix rules from SQLite with versioned caching and safe fallback."""
    global _POLICY_CACHE_KEY, _POLICY_CACHE_RULES
    try:
        from src.core.db import connection as db_conn
        from src.core.db.security_repo import get_policy_rules_version

        cache_key = (str(db_conn.DB_PATH), get_policy_rules_version())
        if _POLICY_CACHE_KEY == cache_key and _POLICY_CACHE_RULES is not None:
            return _POLICY_CACHE_RULES

        rows = sincronizza_policy_matrix_db()
        if not rows:
            return dict(POLICY_MATRIX)
        mappa: Dict[str, ToolPolicyRule] = {}
        for r in rows:
            depts = set(r["allowed_departments"]) if r["allowed_departments"] is not None else None
            mappa[r["tool_name"]] = ToolPolicyRule(
                tool_name=r["tool_name"],
                allowed_roles={normalize_role(x) for x in (r.get("allowed_roles") or [])},
                allowed_agents=set(r.get("allowed_agents") or []),
                allowed_departments=depts,
                base_autonomy=AutonomyLevel(r["base_autonomy"]),
                max_auto_amount=r.get("max_auto_amount"),
            )
        _POLICY_CACHE_KEY = (str(db_conn.DB_PATH), get_policy_rules_version())
        _POLICY_CACHE_RULES = mappa
        return mappa
    except Exception:
        return dict(POLICY_MATRIX)


class PolicyEngine:
    """Policy Decision Point (PDP) deterministico con supporto multi-ruolo e regole dinamiche SQLite."""

    def __init__(self, rules: Optional[Dict[str, ToolPolicyRule]] = None, dynamic_db: bool = True) -> None:
        self._custom_rules = rules
        self._dynamic_db = dynamic_db and (rules is None)

    def _get_rules(self) -> Dict[str, ToolPolicyRule]:
        if self._custom_rules is not None:
            return self._custom_rules
        if self._dynamic_db:
            return carica_regole_effettive()
        return POLICY_MATRIX

    def evaluate(self, req: PolicyRequest) -> PolicyDecision:
        rules = self._get_rules()
        rule = rules.get(req.tool_name)
        if not rule:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="CRITICO",
                reason=f"Tool '{req.tool_name}' non censito nella policy matrix (fail-closed).",
                matched_rule="DEFAULT_DENY_UNKNOWN_TOOL",
            )

        assegnazioni = req.user.tutte_le_assegnazioni()
        ruoli_utente = {normalize_role(a.ruolo) for a in assegnazioni}

        if not (ruoli_utente & rule.allowed_roles):
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Ruoli '{sorted(ruoli_utente)}' non autorizzati per '{req.tool_name}'.",
                matched_rule=f"{rule.tool_name}:ROLE_CHECK",
            )

        if req.agent_name not in rule.allowed_agents:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Agente '{req.agent_name}' non autorizzato a invocare '{req.tool_name}'.",
                matched_rule=f"{rule.tool_name}:AGENT_CHECK",
            )

        if "admin" not in ruoli_utente and rule.allowed_departments is not None:
            coppia_valida = any(
                normalize_role(a.ruolo) in rule.allowed_roles
                and (a.reparto or "").strip() in rule.allowed_departments
                for a in assegnazioni
            )
            if not coppia_valida:
                reparti_str = ", ".join(sorted({(a.reparto or "").strip() for a in assegnazioni}))
                return PolicyDecision(
                    allowed=False,
                    autonomy_level=AutonomyLevel.DENY,
                    risk_score="ALTO",
                    reason=f"Nessuna assegnazione (ruolo, reparto) valida tra [{reparti_str}] per '{req.tool_name}'.",
                    matched_rule=f"{rule.tool_name}:DEPT_CHECK",
                )

        autonomy = rule.base_autonomy
        if autonomy == AutonomyLevel.DENY:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Tool '{req.tool_name}' disabilitato dalla policy corrente (DENY).",
                matched_rule=f"{rule.tool_name}:POLICY_DENY",
            )

        risk = "BASSO" if autonomy == AutonomyLevel.AUTO_EXECUTE else "MEDIO"
        reason = "Operazione conforme alle policy RBAC e agente."

        if req.action_type == "delete" or autonomy == AutonomyLevel.DUAL_APPROVAL:
            autonomy = AutonomyLevel.DUAL_APPROVAL
            risk = "ALTO"
            reason = "Operazione distruttiva: richiesta doppia conferma motivata."

        if req.tool_name == "invoice_create_or_update" and rule.max_auto_amount is not None:
            importo = float(req.params.get("importo", 0.0) or 0.0)
            if importo > rule.max_auto_amount:
                autonomy = AutonomyLevel.DUAL_APPROVAL
                risk = "ALTO"
                reason = (
                    f"Importo fattura ({importo:.2f} EUR) superiore alla soglia di "
                    f"{rule.max_auto_amount:.2f} EUR."
                )

        if req.tool_name == "gmail_send_email":
            allegati = req.params.get("allegati") or []
            destinatario = str(req.params.get("destinatario", "")).strip().lower()
            if allegati or ("@" in destinatario and not destinatario.endswith(tuple(INTERNAL_EMAIL_DOMAINS))):
                autonomy = AutonomyLevel.DUAL_APPROVAL
                risk = "ALTO"
                reason = "Invio email esterno o con allegati: richiesta doppia conferma."

        if req.tool_name == "config_as_code_apply":
            touches_policy = bool(req.params.get("touches_policy_rules"))
            touches_admin = bool(req.params.get("touches_admin_users"))
            if touches_policy or touches_admin:
                autonomy = AutonomyLevel.DUAL_APPROVAL
                risk = "CRITICO"
                targets = []
                if touches_policy:
                    targets.append("policy_rules")
                if touches_admin:
                    targets.append("utenti admin")
                reason = (
                    f"Config-as-Code modifica aree critiche ({', '.join(targets)}): "
                    "richiesta DUAL_APPROVAL motivata."
                )

        return PolicyDecision(
            allowed=True,
            autonomy_level=autonomy,
            risk_score=risk,
            reason=reason,
            matched_rule=f"{rule.tool_name}:ALLOW",
        )