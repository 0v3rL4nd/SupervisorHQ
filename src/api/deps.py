from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core.auth import CurrentUser, decode_and_validate_token
from src.core.database import get_connection

security_scheme = HTTPBearer(auto_error=False)


def get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def get_current_user_with_exp(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
) -> tuple[CurrentUser, int]:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token Bearer mancante.",
        )
    with get_connection() as conn:
        return decode_and_validate_token(credentials.credentials, conn)


def get_current_user(
    auth_data: tuple[CurrentUser, int] = Depends(get_current_user_with_exp),
) -> CurrentUser:
    return auth_data[0]


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.ruolo != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permessi insufficienti: richiesto ruolo admin.",
        )
    return user