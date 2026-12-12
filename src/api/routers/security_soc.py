"""Security SOC router: active JWT sessions, brute-force lockouts, and Mini-SIEM audit log export."""

from __future__ import annotations

from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from src.core.auth import CurrentUser
from src.core.capabilities import require_department
from src.core.db import (
    lista_account_bloccati,
    lista_eventi_sicurezza,
    lista_sessioni_attive,
    registra_evento_sicurezza,
    reset_lockout_account,
    revoca_sessione_jwt,
    revoca_tutte_sessioni_utente,
    statistiche_sicurezza,
)
from src.services.audit_export import build_audit_csv_export, build_audit_json_export

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Security SOC & Mini-SIEM Audit"])


@router.get("/sicurezza/sessioni")
def api_stato_sessioni_e_lockout(
    user: CurrentUser = Depends(require_department("Sicurezza")),
):
    """Restituisce sessioni JWT attive e account in lockout (lettura consentita a tutto il SOC)."""
    sessioni = lista_sessioni_attive()
    for s in sessioni:
        s["is_current"] = bool(user.jti and s["jti"] == user.jti)
    return {
        "status": "ok",
        "sessioni": sessioni,
        "lockouts": lista_account_bloccati(),
    }


@router.post("/sicurezza/sessioni/{jti}/revoca")
def api_revoca_sessione_soc(
    jti: str,
    user: CurrentUser = Depends(require_department("Sicurezza", ruoli_ammessi={"manager"})),
):
    """Revoca immediatamente una singola sessione JWT attiva (Manager SOC / Admin)."""
    if user.jti and jti == user.jti:
        raise HTTPException(
            status_code=400,
            detail="Non puoi revocare la tua sessione corrente; usa il pulsante Esci.",
        )
    revocata = revoca_sessione_jwt(jti=jti, revoked_by=user.username)
    if not revocata:
        raise HTTPException(status_code=404, detail="Sessione non trovata o già revocata.")

    registra_evento_sicurezza(
        modulo="SOC_RESPONSE",
        livello_rischio="ALTO",
        azione="SESSION_REVOKED",
        dettaglio=f"Sessione JWT '{jti[:12]}...' revocata manualmente dal SOC.",
        utente_o_mittente=user.username,
        contesto="soc_sessions",
    )
    return {"status": "ok", "messaggio": "Sessione JWT revocata con successo."}


@router.post("/sicurezza/utenti/{target_username}/revoca-sessioni")
def api_revoca_tutte_sessioni_utente_soc(
    target_username: str,
    user: CurrentUser = Depends(require_department("Sicurezza", ruoli_ammessi={"manager"})),
):
    """Revoca tutte le sessioni JWT attive di un utente compromesso (Manager SOC / Admin)."""
    count = revoca_tutte_sessioni_utente(
        target_username=target_username,
        revoked_by=user.username,
        escludi_jti=user.jti,
    )
    registra_evento_sicurezza(
        modulo="SOC_RESPONSE",
        livello_rischio="ALTO",
        azione="ALL_SESSIONS_REVOKED",
        dettaglio=f"Revocate {count} sessioni attive per l'utente '{target_username}'.",
        utente_o_mittente=user.username,
        contesto="soc_sessions",
    )
    return {"status": "ok", "revocate": count, "messaggio": f"Revocate {count} sessioni per {target_username}."}


@router.post("/sicurezza/lockout/{target_username}/sblocca")
def api_sblocca_account_soc(
    target_username: str,
    user: CurrentUser = Depends(require_department("Sicurezza", ruoli_ammessi={"manager"})),
):
    """Sblocca manualmente un account bloccato per tentativi brute-force (Manager SOC / Admin)."""
    sbloccato = reset_lockout_account(target_username)
    if not sbloccato:
        raise HTTPException(status_code=404, detail=f"Nessun blocco attivo trovato per '{target_username}'.")

    registra_evento_sicurezza(
        modulo="SOC_RESPONSE",
        livello_rischio="MEDIO",
        azione="ACCOUNT_UNLOCKED",
        dettaglio=f"Account '{target_username}' sbloccato manualmente dal SOC.",
        utente_o_mittente=user.username,
        contesto="soc_lockout",
    )
    return {"status": "ok", "messaggio": f"Account '{target_username}' sbloccato."}


@router.get("/sicurezza/audit")
def api_audit_sicurezza(
    limite: int = 50,
    user: CurrentUser = Depends(require_department("Sicurezza")),
):
    try:
        return {
            "status": "ok",
            "kpi": statistiche_sicurezza(),
            "dati": lista_eventi_sicurezza(limite=limite),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore lettura audit log: {str(e)}")


@router.get("/sicurezza/audit/export")
def api_esporta_audit_sicurezza(
    formato: str = "csv",
    limite: int = 500,
    user: CurrentUser = Depends(require_department("Sicurezza")),
):
    fmt = formato.lower().strip()
    if fmt not in {"csv", "json"}:
        raise HTTPException(status_code=400, detail="Formato non supportato. Usa 'csv' oppure 'json'.")

    eventi = lista_eventi_sicurezza(limite=min(limite, 2000))
    ts_file = datetime.now().strftime("%Y%m%d_%H%M%S")

    if fmt == "json":
        payload = build_audit_json_export(
            username=user.username,
            events=eventi,
            kpi=statistiche_sicurezza(),
        )
        return Response(
            content=payload,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="supervisorhq_audit_{ts_file}.json"'},
        )

    return Response(
        content=build_audit_csv_export(eventi),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="supervisorhq_audit_{ts_file}.csv"'},
    )
