from __future__ import annotations

import os
from typing import Literal, Optional
from zoneinfo import ZoneInfo

# Core filesystem paths
BASE_DIR: str = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS_DIR: str = os.path.realpath(os.path.join(BASE_DIR, "docs"))
TOKENS_DIR: str = os.path.join(BASE_DIR, "tokens")
TEMP_INVOICES_DIR: str = os.path.realpath(os.path.join(BASE_DIR, "temp_invoices"))
GOOGLE_CREDENTIALS_FILE: str = os.path.join(BASE_DIR, "credentials.json")
GOOGLE_REDIRECT_URI: str = os.getenv(
    "GOOGLE_REDIRECT_URI",
    "http://127.0.0.1:8000/api/v1/auth/google/callback",
)

# Database & timezone
DEFAULT_DB_PATH: str = os.getenv("SUPERVISOR_DB_PATH", os.path.join(BASE_DIR, "supervisorhq.db"))
TZ_ROME: ZoneInfo = ZoneInfo("Europe/Rome")

# Authentication, JWT & account lockout
DEV_FALLBACK_SECRET: str = "chiave_super_segreta_supervisorhq_2026"
JWT_SECRET_KEY: str = (
    os.getenv("JWT_SECRET_KEY")
    or os.getenv("SUPERVISORHQ_JWT_SECRET")
    or DEV_FALLBACK_SECRET
)
JWT_ALGORITHM: str = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
COOKIE_SECURE: bool = os.getenv("COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes"}
COOKIE_SAMESITE: str = os.getenv("COOKIE_SAMESITE", "lax").strip().lower() or "lax"
ACCESS_COOKIE_NAME: str = "shq_access_token"
REFRESH_COOKIE_NAME: str = "shq_refresh_token"
PORTAL_SESSION_COOKIE_NAME: str = "shq_portal_session"
PORTAL_OTP_TTL_SECONDS: int = int(os.getenv("PORTAL_OTP_TTL_SECONDS", "600"))
PORTAL_SESSION_TTL_SECONDS: int = int(os.getenv("PORTAL_SESSION_TTL_SECONDS", "7200"))

MAX_FAILED_ATTEMPTS: int = int(os.getenv("MAX_FAILED_ATTEMPTS", "5"))
LOCKOUT_MINUTES: int = int(os.getenv("LOCKOUT_MINUTES", "15"))

# Canonical roles & internal email domains
CanonicalRole = Literal["admin", "manager", "operatore"]
VALID_ROLES: frozenset[str] = frozenset({"admin", "manager", "operatore"})
INTERNAL_EMAIL_DOMAINS: frozenset[str] = frozenset({"@azienda.it", "@supervisorhq.local"})


def get_token_encryption_key() -> str:
    """Return the secret material used to derive the Fernet key for OAuth tokens."""
    return (
        os.getenv("SUPERVISOR_TOKEN_KEY", "").strip()
        or os.getenv("JWT_SECRET_KEY", "").strip()
        or os.getenv("SUPERVISORHQ_JWT_SECRET", "").strip()
        or DEV_FALLBACK_SECRET
    )


def normalize_role(role: Optional[str]) -> CanonicalRole:
    """Normalize legacy or mixed-case role values into one of the 3 canonical roles."""
    raw = (role or "").strip()
    if raw.upper().startswith("ROLE_"):
        raw = raw[5:]
    normalized = raw.strip().lower()
    if normalized in VALID_ROLES:
        return normalized  # type: ignore[return-value]
    return "operatore"
