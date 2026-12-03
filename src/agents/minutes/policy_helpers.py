from __future__ import annotations

from typing import Optional

from src.core.auth import CurrentUser, normalizza_ruolo
from src.core.database import ottieni_dipendente, registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

POLICY_ENGINE_VERBALI = PolicyEngine()


def costruisci_utente_verbale(username: str, is_admin: bool) -> CurrentUser:
    dip = ottieni_dipendente(username) or {}
    fallback = "admin" if is_admin else "operatore"
    raw = (dip.get("ruolo") or "").strip()
    ruolo = normalizza_ruolo(raw) if raw else fallback
    reparto = dip.get("reparto") or "Generale"
    return CurrentUser(
        username=username,
        ruolo=ruolo,
        reparto=reparto,
        jti=f"minutes:{username}",
    )


def is_approved_for_decision(
    *,
    user: CurrentUser,
    tool_name: str,
    agent_name: str,
    action_type: str,
    params: dict,
    dual_approved: bool,
) -> bool:
    dec = POLICY_ENGINE_VERBALI.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name=tool_name,
            action_type=action_type,
            params=params,
            delegation_chain=["minutes_agent", agent_name],
        )
    )
    if dec.autonomy_level == AutonomyLevel.DUAL_APPROVAL:
        return bool(dual_approved)
    return True


def esegui_con_policy_verbale(
    *,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    tool_fn,
    params: dict,
    approved: bool = True,
    apply_dlp: bool = True,
):
    return execute_with_policy(
        engine=POLICY_ENGINE_VERBALI,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        tool_fn=tool_fn,
        params=params,
        delegation_chain=["minutes_agent", agent_name] if agent_name != "minutes_agent" else ["minutes_agent"],
        approved=approved,
        apply_dlp=apply_dlp,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )


def risolvi_email_partecipanti(nomi_o_email: list[str], rubrica: list[dict]) -> tuple[list[str], list[str]]:
    """Mappa i nomi citati nel verbale sulle email aziendali reali; segnala chi non ha email."""
    risolte = []
    non_trovati = []

    for voce in nomi_o_email:
        v = voce.strip()
        if "@" in v:
            risolte.append(v)
            continue

        v_low = v.lower()
        match = next(
            (
                d
                for d in rubrica
                if v_low in d["nome_completo"].lower() or v_low == d["username"].lower()
            ),
            None,
        )
        if match and match.get("email_aziendale"):
            risolte.append(match["email_aziendale"])
        else:
            non_trovati.append(v)

    return list(dict.fromkeys(risolte)), non_trovati


def risolvi_username_assegnatario(
    nome_o_email: Optional[str],
    rubrica: list[dict],
    fallback_username: str,
) -> str:
    """Risolve il nome/email estratto dal verbale nello username reale della tabella dipendenti."""
    if not nome_o_email:
        return fallback_username
    target = nome_o_email.strip().lower()
    for d in rubrica:
        if (
            target == d["username"].lower()
            or target in d["nome_completo"].lower()
            or (d.get("email_aziendale") and target == d["email_aziendale"].lower())
        ):
            return d["username"]
    return fallback_username