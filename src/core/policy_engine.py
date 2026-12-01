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
    DENY = "DENY"
    AUTO_EXECUTE = "AUTO_EXECUTE"
    SINGLE_APPROVAL = "SINGLE_APPROVAL"
    DUAL_APPROVAL = "DUAL_APPROVAL"


class PolicyRequest(BaseModel):
    user: CurrentUser
    agent_name: str
    tool_name: str
    action_type: str  # "read", "create", "update", "delete", "external_send", "commit"
    params: Dict[str, Any] = {}
    delegation_chain: List[str] = []


class PolicyDecision(BaseModel):
    allowed: bool
    autonomy_level: AutonomyLevel
    risk_score: str  # "BASSO", "MEDIO", "ALTO", "CRITICO"
    reason: str
    matched_rule: str


@dataclass(frozen=True)
class ToolPolicyRule:
    tool_name: str
    allowed_roles: Set[str]
    allowed_agents: Set[str]
    allowed_departments: Optional[Set[str]] = None
    base_autonomy: AutonomyLevel = AutonomyLevel.SINGLE_APPROVAL
    max_auto_amount: Optional[float] = None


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
        allowed_departments={"Direzione", "Amministrazione", "Contabilità", "Assistenza Tecnica", "Commerciale", "Generale"},
        base_autonomy=AutonomyLevel.SINGLE_APPROVAL,
    ),
    "kb_delete_document": ToolPolicyRule(
        tool_name="kb_delete_document",
        allowed_roles={"admin"},
        allowed_agents={"Documenti", "Supervisor"},
        base_autonomy=AutonomyLevel.DUAL_APPROVAL,
    ),
}


class PolicyEngine:
    """Policy Decision Point (PDP) deterministico per ruoli, agenti, reparti e parametri."""

    def __init__(self, rules: Optional[Dict[str, ToolPolicyRule]] = None) -> None:
        self.rules = rules or POLICY_MATRIX

    def evaluate(self, req: PolicyRequest) -> PolicyDecision:
        rule = self.rules.get(req.tool_name)
        if not rule:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="CRITICO",
                reason=f"Tool '{req.tool_name}' non censito nella policy matrix (fail-closed).",
                matched_rule="DEFAULT_DENY_UNKNOWN_TOOL",
            )

        ruolo_norm = _normalizza_ruolo(req.user.ruolo)
        reparto_norm = (req.user.reparto or "").strip()

        if ruolo_norm not in rule.allowed_roles:
            return PolicyDecision(
                allowed=False,
                autonomy_level=AutonomyLevel.DENY,
                risk_score="ALTO",
                reason=f"Ruolo '{req.user.ruolo}' non autorizzato per '{req.tool_name}'.",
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

        if ruolo_norm != "admin" and rule.allowed_departments is not None:
            if reparto_norm not in rule.allowed_departments:
                return PolicyDecision(
                    allowed=False,
                    autonomy_level=AutonomyLevel.DENY,
                    risk_score="ALTO",
                    reason=f"Reparto '{req.user.reparto}' non abilitato per '{req.tool_name}'.",
                    matched_rule=f"{rule.tool_name}:DEPT_CHECK",
                )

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