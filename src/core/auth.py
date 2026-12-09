from __future__ import annotations

import os
import sqlite3
from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.core.db.security_repo import _assicura_tabelle_soc

SECRET_KEY = (
    os.getenv("JWT_SECRET_KEY")
    or os.getenv("SUPERVISORHQ_JWT_SECRET")
    or "chiave_super_segreta_supervisorhq_2026"
)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

RuoloCanonico = Literal["admin", "manager", "operatore"]


class RoleAssignment(BaseModel):
    """Singola assegnazione (ruolo, reparto): evita escalation trasversale tra reparti diversi."""
    ruolo: RuoloCanonico
    reparto: str


class CurrentUser(BaseModel):
    """
    Identità autenticata propagata in tutto il backend (router, PolicyEngine, tool protetti).
    """
    username: str
    ruolo: RuoloCanonico
    reparto: str
    jti: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)

    def tutte_le_assegnazioni(self) -> list[RoleAssignment]:
        if self.assegnazioni:
            return self.assegnazioni
        return [RoleAssignment(ruolo=self.ruolo, reparto=self.reparto)]

    @property
    def ruoli(self) -> set[str]:
        return {a.ruolo for a in self.tutte_le_assegnazioni()}

    @property
    def reparti(self) -> set[str]:
        return {a.reparto for a in self.tutte_le_assegnazioni()}

    @property
    def is_admin(self) -> bool:
        return "admin" in self.ruoli

    def ha_reparto(self, reparto: str, ruoli_ammessi: set[str] | None = None) -> bool:
        if self.is_admin:
            return True
        target = reparto.strip().lower()
        for a in self.tutte_le_assegnazioni():
            if a.reparto.strip().lower() == target:
                if ruoli_ammessi is None or a.ruolo in ruoli_ammessi:
                    return True
        return False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    ruolo: RuoloCanonico
    reparto: str
    assegnazioni: list[RoleAssignment] = Field(default_factory=list)
    jti: str


def normalizza_ruolo(ruolo_db: Optional[str]) -> RuoloCanonico:
    """Converte varianti DB legacy ('ROLE_ADMIN', 'ADMIN', 'Manager') nei 3 ruoli canonici."""
    r = (ruolo_db or "").strip().upper()
    if r in {"ADMIN", "ROLE_ADMIN"}:
        return "admin"
    if r in {"MANAGER", "ROLE_MANAGER"}:
        return "manager"
    return "operatore"


def init_auth_tables(conn: sqlite3.Connection) -> None:
    """Inizializza le tabelle canoniche di sessione JWT e lockout account (`active_sessions`, `account_lockouts`)."""
    _assicura_tabelle_soc(conn)
    conn.commit()