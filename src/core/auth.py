from __future__ import annotations

import sqlite3

from pydantic import BaseModel, Field

from src.core.config import CanonicalRole, normalize_role
from src.core.db.security_repo import _assicura_tabelle_soc

RuoloCanonico = CanonicalRole
normalizza_ruolo = normalize_role


class RoleAssignment(BaseModel):
    """Single (role, department) assignment preventing cross-department privilege escalation."""
    ruolo: CanonicalRole
    reparto: str


class CurrentUser(BaseModel):
    """Authenticated identity propagated across routers, PolicyEngine, and protected tools."""
    username: str
    ruolo: CanonicalRole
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


def init_auth_tables(conn: sqlite3.Connection) -> None:
    """Initialize JWT session and account lockout tables."""
    _assicura_tabelle_soc(conn)
    conn.commit()