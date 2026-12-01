from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel

from src.core.auth import CurrentUser


def _normalizza_ruolo(ruolo: Optional[str]) -> str:
    """Normalizza ruoli come 'ROLE_ADMIN', 'ADMIN' o 'Operatore' in minuscolo canonico."""
    raw = (ruolo or "").strip()
    if raw.upper().startswith("ROLE_"):
        raw = raw[5:]
    return raw.strip().lower()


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
    """Regola statica di default per singolo tool nella POLICY_MATRIX."""
    tool_name: str
    allowed_roles: Set[str]
    allowed_agents: Set[str]
    allowed_departments: Optional[Set[str]] = None
    base_autonomy: AutonomyLevel = AutonomyLevel.SINGLE_APPROVAL
    max_auto_amount: Optional[float] = None


# Matrice di autorizzazione predefinita (base su cui opererà l'editor Admin nel Blocco 2)
POLICY_MATRIX: Dict[str, ToolPolicyRule] = {
    "calendar_read_freebusy": ToolPolicyRule(
        tool_name="calendar_read_freebusy",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Agenda", "minutes_agent", "Supervisor"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "calendar_create_event": ToolPolicyRule(
        tool_name="calendar_create_event",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Agenda", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "gmail_send_email": ToolPolicyRule(
        tool_name="gmail_send_email",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Commerciale", "Supporto", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "docs_read": ToolPolicyRule(
        tool_name="docs_read",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Documenti", "Supporto", "Commerciale", "Contabilita", "minutes_agent", "Supervisor"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "docs_write": ToolPolicyRule(
        tool_name="docs_write",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Documenti", "Commerciale", "Contabilita", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "ticket_create": ToolPolicyRule(
        tool_name="ticket_create",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supporto", "ticket_resolution_agent", "minutes_agent"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "ticket_update": ToolPolicyRule(
        tool_name="ticket_update",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supporto", "ticket_resolution_agent", "minutes_agent"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "invoice_create_or_update": ToolPolicyRule(
        tool_name="invoice_create_or_update",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Contabilita", "minutes_agent"},
        allowed_departments={"Amministrazione", "Contabilità", "Direzione", "Generale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
        max_auto_amount=1000.0,
    ),
    "record_delete": ToolPolicyRule(
        tool_name="record_delete",
        allowed_roles={"admin"},
        allowed_agents={"minutes_agent", "Catalogo", "Contabilita"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    "kb_search_rbac": ToolPolicyRule(
        tool_name="kb_search_rbac",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Supervisor", "Documenti", "Supporto", "Commerciale", "Contabilita", "minutes_agent"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "kb_index_document": ToolPolicyRule(
        tool_name="kb_index_document",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Documenti", "minutes_agent", "Supervisor"},
        allowed_departments={"Direzione", "Amministrazione", "Contabilità", "Assistenza Tecnica", "Commerciale", "Sicurezza", "Generale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "kb_delete_document": ToolPolicyRule(
        tool_name="kb_delete_document",
        allowed_roles={"admin"},
        allowed_agents={"Documenti", "Supervisor"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
    # --- Regole dedicate al Reparto Sicurezza (SOC) ---
    "security_audit_read": ToolPolicyRule(
        tool_name="security_audit_read",
        allowed_roles={"admin", "manager", "operatore"},
        allowed_agents={"Sicurezza", "Supervisor"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.AUTO_EXECUTE,
    ),
    "security_session_revoke": ToolPolicyRule(
        tool_name="security_session_revoke",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Sicurezza", "Supervisor"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "security_account_unlock": ToolPolicyRule(
        tool_name="security_account_unlock",
        allowed_roles={"admin", "manager"},
        allowed_agents={"Sicurezza", "Supervisor"},
        allowed_departments={"Sicurezza", "Direzione"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "policy_matrix_write": ToolPolicyRule(
        tool_name="policy_matrix_write",
        allowed_roles={"admin"},
        allowed_agents={"Supervisor", "Sicurezza"},
        allowed_departments={"Direzione", "Sicurezza"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
}


class PolicyEngine:
    """Policy Decision Point (PDP) deterministico con supporto multi-ruolo per reparto."""

    def __init__(self, rules: Optional[Dict[str, ToolPolicyRule]] = None) -> None:
        self.rules = rules or POLICY_MATRIX

    def evaluate(self, req: PolicyRequest) -> PolicyDecision:
        # 1. Fail-closed: qualsiasi tool non censito viene negato di default
        rule = self.rules.get(req.tool_name)
        if not rule:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="CRITICO",
                reason=f"Tool '{req.tool_name}' non censito nella policy matrix (fail-closed).",
                matched_rule="DEFAULT_DENY_UNKNOWN_TOOL",
            )

        # 2. Controllo ruoli (unione di tutte le assegnazioni dell'utente)
        assegnazioni = req.user.tutte_le_assegnazioni()
        ruoli_utente = {_normalizza_ruolo(a.ruolo) for a in assegnazioni}

        if not (ruoli_utente & rule.allowed_roles):
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Ruoli '{sorted(ruoli_utente)}' non autorizzati per '{req.tool_name}'.",
                matched_rule=f"{rule.tool_name}:ROLE_CHECK",
            )

        # 3. Controllo agente invocante (impedisce che un agente usi tool fuori dominio)
        if req.agent_name not in rule.allowed_agents:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Agente '{req.agent_name}' non autorizzato a invocare '{req.tool_name}'.",
                matched_rule=f"{rule.tool_name}:AGENT_CHECK",
            )

        # 4. Controllo coppia (ruolo, reparto): evita escalation trasversale tra reparti
        if "admin" not in ruoli_utente and rule.allowed_departments is not None:
            coppia_valida = any(
                _normalizza_ruolo(a.ruolo) in rule.allowed_roles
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

        # 5. Calcolo dinamico del livello di autonomia e del rischio
        autonomy = rule.base_autonomy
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
            destinatario = str(req.params.get("destinatario", ""))
            if allegati or ("@" in destinatario and not destinatario.endswith("@azienda.it")):
                autonomy = AutonomyLevel.DUAL_APPROVAL
                risk = "ALTO"
                reason = "Invio email esterno o con allegati: richiesta doppia conferma."

        return PolicyDecision(
            allowed=True,
            autonomy_level=autonomy,
            risk_score=risk,
            reason=reason,
            matched_rule=f"{rule.tool_name}:ALLOW",
        )