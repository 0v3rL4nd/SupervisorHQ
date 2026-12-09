import csv
import io
import json
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from src.api.schemas import AggiornaAssegnazioniRequest, AggiornaPolicyRuleRequest, CreaDipendenteRequest
from src.core.async_jobs import lista_jobs, ottieni_job
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin, require_department, get_current_employee
from src.core.database import (
    imposta_assegnazioni_dipendente,
    lista_account_bloccati,
    lista_dipendenti,
    lista_eventi_sicurezza,
    lista_sessioni_attive,
    ottieni_assegnazioni_dipendente,
    registra_evento_sicurezza,
    reset_lockout_account,
    revoca_sessione_jwt,
    revoca_tutte_sessioni_utente,
    salva_policy_rule_db,
    statistiche_sicurezza, elimina_dipendente, crea_dipendente,
)
from src.core.policy_engine import (
    AutonomyLevel,
    reset_policy_matrix_db,
    sincronizza_policy_matrix_db,
)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Sicurezza Mini-SIEM, Policy Matrix & Utenti"])


def _sanitizza_cella_csv(valore) -> str:
    """Previene CSV/Formula Injection in Excel/Sheets neutralizzando prefissi =, +, -, @."""
    testo = "" if valore is None else str(valore)
    if testo and testo[0] in ("=", "+", "-", "@"):
        return "'" + testo
    return testo


# --- GESTIONE UTENTI & MULTI-RUOLO (SOLO ADMIN) ---
@router.get("/utenti")
def api_lista_utenti_admin(user: CurrentUser = Depends(require_admin())):
    """Restituisce tutti i dipendenti con le relative assegnazioni (ruolo, reparto). Solo Admin."""
    utenti = lista_dipendenti()
    for u in utenti:
        u["assegnazioni"] = ottieni_assegnazioni_dipendente(u["username"])
    return {"status": "ok", "dati": utenti}


@router.put("/utenti/{target_username}/assegnazioni")
def api_aggiorna_assegnazioni_utente(
    target_username: str,
    req: AggiornaAssegnazioniRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Aggiorna le coppie (ruolo, reparto) di un dipendente e registra l'evento in audit log."""
    try:
        nuove = imposta_assegnazioni_dipendente(target_username, req.assegnazioni)
        registra_evento_sicurezza(
            modulo="RBAC_ADMIN",
            livello_rischio="MEDIO",
            azione="RUOLI_AGGIORNATI",
            dettaglio=f"Assegnazioni aggiornate per '{target_username}': {nuove}",
            utente_o_mittente=user.username,
            contesto="admin_panel",
        )
        return {"status": "ok", "dati": nuove}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# --- POLICY MATRIX DINAMICA (SOLA LETTURA SOC / EDITABILE ADMIN) ---
@router.get("/policy")
def api_lista_policy_matrix(
    user: CurrentUser = Depends(require_department("Sicurezza")),
):
    """Restituisce la Policy Matrix attiva (accessibile al reparto Sicurezza e agli Admin)."""
    return {"status": "ok", "dati": sincronizza_policy_matrix_db()}


@router.put("/policy/{tool_name}")
def api_aggiorna_policy_rule(
    tool_name: str,
    req: AggiornaPolicyRuleRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Modifica una regola della Policy Matrix su SQLite (solo Admin) e registra l'evento nel SIEM."""
    ruoli_validi = {"admin", "manager", "operatore"}
    ruoli_puliti = sorted({r.strip().lower() for r in req.allowed_roles if r.strip().lower() in ruoli_validi})
    if not ruoli_puliti:
        raise HTTPException(status_code=400, detail="Seleziona almeno un ruolo valido (admin, manager, operatore).")

    agenti_puliti = sorted({a.strip() for a in req.allowed_agents if a.strip()})
    if not agenti_puliti:
        raise HTTPException(status_code=400, detail="Specifica almeno un agente autorizzato.")

    try:
        autonomy_norm = AutonomyLevel(req.base_autonomy.strip().upper()).value
    except ValueError:
        raise HTTPException(status_code=400, detail="Livello di autonomia non valido.")

    reparti_puliti = None
    if req.allowed_departments is not None:
        lista_rep = sorted({d.strip() for d in req.allowed_departments if d.strip()})
        reparti_puliti = lista_rep if lista_rep else None

    if req.max_auto_amount is not None and req.max_auto_amount < 0:
        raise HTTPException(status_code=400, detail="La soglia importo non può essere negativa.")

    salva_policy_rule_db(
        tool_name=tool_name.strip(),
        allowed_roles=ruoli_puliti,
        allowed_agents=agenti_puliti,
        allowed_departments=reparti_puliti,
        base_autonomy=autonomy_norm,
        max_auto_amount=req.max_auto_amount,
        updated_by=user.username,
    )
    registra_evento_sicurezza(
        modulo="POLICY_MATRIX",
        livello_rischio="ALTO",
        azione="POLICY_UPDATED",
        dettaglio=(
            f"Regola '{tool_name}' aggiornata: ruoli={ruoli_puliti}, reparti={reparti_puliti or 'TUTTI'}, "
            f"autonomia={autonomy_norm}, soglia={req.max_auto_amount}"
        ),
        utente_o_mittente=user.username,
        contesto="policy_editor",
    )
    return {"status": "ok", "dati": sincronizza_policy_matrix_db()}


@router.post("/policy/reset")
def api_reset_policy_matrix(user: CurrentUser = Depends(require_admin())):
    """Ripristina l'intera Policy Matrix ai valori di fabbrica (solo Admin)."""
    dati = reset_policy_matrix_db(username=user.username)
    registra_evento_sicurezza(
        modulo="POLICY_MATRIX",
        livello_rischio="ALTO",
        azione="POLICY_RESET",
        dettaglio="Policy Matrix ripristinata ai valori di default.",
        utente_o_mittente=user.username,
        contesto="policy_editor",
    )
    return {"status": "ok", "dati": dati}


# --- SESSIONI JWT & ACCOUNT LOCKOUT (SOC + ADMIN) ---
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


# --- SICUREZZA & AUDIT LOG (MINI-SIEM) ---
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
        payload = json.dumps(
            {
                "generato_da": user.username,
                "timestamp_export": datetime.now().isoformat(timespec="seconds"),
                "kpi": statistiche_sicurezza(),
                "eventi": eventi,
            },
            ensure_ascii=False,
            indent=2,
        )
        return Response(
            content=payload,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="supervisorhq_audit_{ts_file}.json"'},
        )

    campi = ["id", "timestamp", "modulo", "livello_rischio", "azione", "utente_o_mittente", "contesto", "dettaglio"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=campi)
    writer.writeheader()
    for ev in eventi:
        writer.writerow({k: _sanitizza_cella_csv(ev.get(k, "")) for k in campi})

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="supervisorhq_audit_{ts_file}.csv"'},
    )

@router.post("/utenti")
def api_crea_utente_admin(
    req: CreaDipendenteRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Crea un nuovo account dipendente da GUI Admin e registra l'evento nel Mini-SIEM."""
    try:
        creato = crea_dipendente(
            username=req.username,
            password=req.password,
            nome_completo=req.nome_completo,
            ruolo=req.ruolo,
            reparto=req.reparto,
        )
        registra_evento_sicurezza(
            modulo="RBAC_ADMIN",
            livello_rischio="ALTO",
            azione="USER_CREATED",
            dettaglio=(
                f"Nuovo utente '{creato['username']}' creato "
                f"(ruolo={creato['ruolo']}, reparto={creato['reparto']})."
            ),
            utente_o_mittente=user.username,
            contesto="admin_panel",
        )
        return {"status": "ok", "dati": creato}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/utenti/{target_username}")
def api_elimina_utente_admin(
    target_username: str,
    user: CurrentUser = Depends(require_admin()),
):
    """Elimina un dipendente dal sistema e invalida i suoi token JWT (solo Admin)."""
    target = target_username.strip()
    if target.lower() == user.username.lower():
        raise HTTPException(
            status_code=400,
            detail="Non puoi eliminare il tuo stesso account amministratore mentre sei connesso.",
        )

    eliminato = elimina_dipendente(target)
    if not eliminato:
        raise HTTPException(status_code=404, detail=f"Utente '{target}' non trovato.")

    registra_evento_sicurezza(
        modulo="RBAC_ADMIN",
        livello_rischio="ALTO",
        azione="USER_DELETED",
        dettaglio=f"Account dipendente '{target}' eliminato e sessioni revocate.",
        utente_o_mittente=user.username,
        contesto="admin_panel",
    )
    return {"status": "ok", "messaggio": f"Utente '{target}' eliminato con successo."}

@router.get("/jobs")
def api_lista_background_jobs(
    limite: int = 30,
    user: CurrentUser = Depends(get_current_employee),
):
    """Restituisce lo stato dei job asincroni in coda o completati."""
    return {"status": "ok", "dati": lista_jobs(limite=min(limite, 100))}


@router.get("/jobs/{job_id}")
def api_dettaglio_background_job(
    job_id: str,
    user: CurrentUser = Depends(get_current_employee),
):
    """Restituisce stato e risultato di uno specifico job asincrono."""
    job = ottieni_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' non trovato.")
    return {"status": "ok", "dati": job}