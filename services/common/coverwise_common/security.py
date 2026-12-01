"""JWT verification, role checks and internal-token guard shared by all services."""

import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config
from .errors import ApiError

ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def create_access_token(user_id: int, email: str, role: str) -> tuple[str, int]:
    minutes = config.jwt_expire_minutes()
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "email": email, "role": role, "iat": now, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(claims, config.jwt_secret(), algorithm=ALGORITHM), minutes * 60


def decode_token(token: str) -> CurrentUser:
    try:
        claims = jwt.decode(token, config.jwt_secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
        return CurrentUser(id=int(claims["sub"]), email=str(claims.get("email", "")), role=str(claims.get("role", "")))
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(401, "Token has expired") from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise ApiError(401, "Invalid authentication token") from exc


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise ApiError(401, "Authentication required")
    user = decode_token(creds.credentials)
    if user.role not in ("customer", "admin"):
        raise ApiError(401, "Invalid authentication token")
    return user


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_admin:
        raise ApiError(403, "Administrator access required")
    return user


def require_internal(x_internal_token: str | None = Header(default=None)) -> None:
    if not x_internal_token or not hmac.compare_digest(x_internal_token, config.internal_token()):
        raise ApiError(403, "Internal access only")
