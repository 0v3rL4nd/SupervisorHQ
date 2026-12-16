"""Hardened Config-as-Code department-scoped router (YAML/JSON/Plain-Text, file upload, remote sync, preview, rollback)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
import yaml

from src.api.schemas import ConfigImportRequest, ConfigRemoteSyncRequest, ConfigRollbackRequest
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee
from src.core.policy_pep import ApprovalRequiredError, PolicyDeniedError
from src.services.config_as_code_service import (
    MAX_CONFIG_BYTES,
    ConfigPayloadTooLargeError,
    ConfigSecurityError,
    ConfigValidationError,
    apply_config_payload,
    enforce_config_department_scope,
    export_current_config_for_user,
    fetch_remote_config,
    get_allowed_config_sections,
    list_snapshots_for_user,
    parse_config_input,
    preview_config_input,
    rollback_config_snapshot,
)

router = APIRouter(prefix="/api/v1/amministrazione/config", tags=["Config-as-Code"])


def _raise_http_for_config_error(exc: Exception) -> None:
    if isinstance(exc, ConfigPayloadTooLargeError):
        raise HTTPException(status_code=413, detail=str(exc))
    if isinstance(exc, (ConfigSecurityError, PolicyDeniedError, ApprovalRequiredError)):
        raise HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ConfigValidationError):
        raise HTTPException(status_code=422, detail=str(exc))
    raise HTTPException(status_code=400, detail=f"Errore configurazione: {exc}")


async def _read_plain_text_upload(file: UploadFile) -> tuple[str, str]:
    """Read any uploaded plain-text/config file (YAML/JSON/TXT/MD/etc.) enforcing size, UTF-8, and non-binary guards."""
    raw_bytes = await file.read(MAX_CONFIG_BYTES + 1)
    if len(raw_bytes) > MAX_CONFIG_BYTES:
        raise ConfigPayloadTooLargeError(
            f"File configurazione troppo grande (massimo {MAX_CONFIG_BYTES} byte)."
        )
    if not raw_bytes:
        raise ConfigValidationError("Il file caricato è vuoto.")
    if b"\x00" in raw_bytes[:4096] or raw_bytes.lstrip().startswith(b"#!"):
        raise ConfigSecurityError(
            "File binario o script eseguibile rifiutato: carica solo file di testo UTF-8 (YAML, JSON, TXT, MD, ecc.)."
        )
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigValidationError(
            "Il file caricato non è un file di testo UTF-8 valido."
        ) from exc

    filename = (file.filename or "config.txt").strip()
    low = filename.lower()
    if low.endswith(".json"):
        fmt = "json"
    elif low.endswith((".yaml", ".yml")):
        fmt = "yaml"
    else:
        fmt = "auto"
    return raw_text, fmt


@router.get("/scope")
def api_config_scope(user: CurrentUser = Depends(get_current_employee)):
    """Return the Config-as-Code sections authorized for the current user."""
    return {
        "status": "ok",
        "dati": {
            "username": user.username,
            "is_admin": user.is_admin,
            "allowed_sections": sorted(get_allowed_config_sections(user)),
        },
    }


@router.get("/export")
def api_export_config(
    section: str | None = Query(default=None),
    fmt: str = Query(default="json"),
    user: CurrentUser = Depends(get_current_employee),
):
    """Export only the Config-as-Code sections authorized for the current user's department."""
    try:
        data = export_current_config_for_user(user, target_section=section)
        if fmt.strip().lower() in {"yaml", "yml"}:
            return {
                "status": "ok",
                "dati": data,
                "yaml": yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
            }
        return {"status": "ok", "dati": data}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.get("/snapshots")
def api_list_config_snapshots(
    limite: int = 20,
    section: str | None = Query(default=None),
    user: CurrentUser = Depends(get_current_employee),
):
    """List saved pre-change Config-as-Code snapshots visible to the user's department."""
    try:
        return {
            "status": "ok",
            "dati": list_snapshots_for_user(user, limit=limite, target_section=section),
        }
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/snapshots/{snapshot_id}/rollback")
def api_rollback_config_snapshot(
    snapshot_id: int,
    req: ConfigRollbackRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    """Rollback to a previous SQLite snapshot (department-scoped + PEP DUAL_APPROVAL)."""
    try:
        esito = rollback_config_snapshot(
            snapshot_id,
            actor=user,
            conferma_critica=req.conferma_critica,
            motivo_conferma=req.motivo_conferma,
        )
        return {"status": "ok", "dati": esito}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/preview")
def api_preview_config(
    req: ConfigImportRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    """Dry-run parse & security validation (YAML, JSON, or plain natural-language text)."""
    try:
        enforce_config_department_scope(user, target_section=req.target_section)
        anteprima = preview_config_input(
            req.content,
            actor=user,
            fmt=req.format,
            target_section=req.target_section,
        )
        return {"status": "ok", "dati": anteprima}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/preview-file")
async def api_preview_config_file(
    file: UploadFile = File(...),
    target_section: str | None = Form(None),
    user: CurrentUser = Depends(get_current_employee),
):
    """Dry-run parse & security validation from any uploaded plain-text/YAML/JSON file."""
    try:
        enforce_config_department_scope(user, target_section=target_section)
        raw_text, fmt = await _read_plain_text_upload(file)
        anteprima = preview_config_input(
            raw_text,
            actor=user,
            fmt=fmt,
            target_section=target_section,
        )
        anteprima["filename"] = file.filename or "config.txt"
        return {"status": "ok", "dati": anteprima}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/import")
def api_import_config(
    req: ConfigImportRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    """Safely parse (YAML, JSON, or plain text), validate department scope & PEP, snapshot, and apply."""
    try:
        enforce_config_department_scope(user, target_section=req.target_section)
        doc, detected_mode = parse_config_input(
            req.content,
            fmt=req.format,
            actor=user,
            target_section=req.target_section,
        )
        esito = apply_config_payload(
            doc,
            actor=user,
            source=f"direct_import:{detected_mode}",
            target_section=req.target_section,
            conferma_critica=req.conferma_critica,
            motivo_conferma=req.motivo_conferma,
        )
        esito["detected_mode"] = detected_mode
        return {"status": "ok", "dati": esito}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/import-file")
async def api_import_config_file(
    file: UploadFile = File(...),
    target_section: str | None = Form(None),
    conferma_critica: bool = Form(False),
    motivo_conferma: str | None = Form(None),
    user: CurrentUser = Depends(get_current_employee),
):
    """Upload ANY plain-text/YAML/JSON file (max 64 KiB) and apply it through the hardened pipeline."""
    try:
        enforce_config_department_scope(user, target_section=target_section)
        raw_text, fmt = await _read_plain_text_upload(file)
        doc, detected_mode = parse_config_input(
            raw_text,
            fmt=fmt,
            actor=user,
            target_section=target_section,
        )
        esito = apply_config_payload(
            doc,
            actor=user,
            source=f"upload:{file.filename or 'config.txt'}",
            target_section=target_section,
            conferma_critica=conferma_critica,
            motivo_conferma=motivo_conferma,
        )
        esito["detected_mode"] = detected_mode
        return {"status": "ok", "dati": esito}
    except Exception as exc:
        _raise_http_for_config_error(exc)


@router.post("/sync-remote")
def api_sync_remote_config(
    req: ConfigRemoteSyncRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    """Fetch a remote YAML/JSON/text config through strict anti-SSRF controls and apply it."""
    try:
        enforce_config_department_scope(user, target_section=req.target_section)
        raw_text = fetch_remote_config(req.url)
        doc, detected_mode = parse_config_input(
            raw_text,
            fmt=req.format,
            actor=user,
            target_section=req.target_section,
        )
        esito = apply_config_payload(
            doc,
            actor=user,
            source=f"remote:{req.url}",
            target_section=req.target_section,
            conferma_critica=req.conferma_critica,
            motivo_conferma=req.motivo_conferma,
        )
        esito["detected_mode"] = detected_mode
        return {"status": "ok", "dati": esito}
    except (
        ConfigPayloadTooLargeError,
        ConfigSecurityError,
        PolicyDeniedError,
        ApprovalRequiredError,
        ConfigValidationError,
    ) as exc:
        _raise_http_for_config_error(exc)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Errore sincronizzazione remota: {exc}")
