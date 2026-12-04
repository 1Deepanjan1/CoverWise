import hashlib
import logging
import os

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.http import call_service, notify
from coverwise_common.ratelimit import SlidingWindowLimiter
from coverwise_common.security import CurrentUser, create_access_token, get_current_user, require_admin

from .database import database
from .models import User
from .passwords import hash_password, verify_password
from .schemas import LoginRequest, RegisterRequest, TokenOut, UserOut

logger = logging.getLogger("auth")
router = APIRouter(prefix="/auth", tags=["auth"])

# Per-account lockout after repeated wrong passwords (the gateway also limits attempts per IP). It applies to
# unknown emails too, so the response never reveals whether an account exists. In memory: resets on restart.
failed_logins = SlidingWindowLimiter()


def _lockout_settings() -> tuple[int, int]:
    return int(os.getenv("LOGIN_MAX_FAILURES", "5")), int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))


def _login_key(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()  # don't keep plain emails in memory


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterRequest, request: Request, db: Session = Depends(database.session)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ApiError(409, "An account with this email already exists", "EMAIL_TAKEN")
    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name, role="customer")
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(409, "An account with this email already exists", "EMAIL_TAKEN") from exc
    db.refresh(user)
    rid = request.state.request_id
    try:
        call_service(
            "POST",
            "customer",
            "/internal/customers",
            json={"user_id": user.id, "full_name": user.full_name, "email": user.email, "phone": body.phone},
            request_id=rid,
        )
    except ApiError:
        # Profile is also lazily created on first GET /customers/me, so registration still succeeds.
        logger.warning("customer_profile_create_failed", extra={"user_id": user.id})
    notify(user.id, "WELCOME", "Welcome to CoverWise", f"Hi {user.full_name}, your account is ready.", request_id=rid)
    logger.info("user_registered", extra={"user_id": user.id})
    return user


@router.post("/login", response_model=TokenOut)
def login(body: LoginRequest, db: Session = Depends(database.session)):
    email = body.email.lower()
    key = _login_key(email)
    max_failures, window = _lockout_settings()
    failures, retry_after = failed_logins.count(key, window)
    if failures >= max_failures:
        logger.warning("login_locked")
        raise ApiError(
            429,
            "Too many failed sign-in attempts. Please wait a few minutes and try again.",
            "LOGIN_LOCKED",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.scalar(select(User).where(User.email == email))
    ok = verify_password(body.password, user.password_hash if user else None)
    if not user or not ok or not user.is_active:
        failed_logins.record(key)
        logger.info("login_failed")
        raise ApiError(401, "Invalid email or password")
    failed_logins.clear(key)
    token, expires_in = create_access_token(user.id, user.email, user.role)
    logger.info("login_success", extra={"user_id": user.id})
    return TokenOut(access_token=token, expires_in=expires_in, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(current: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    user = db.get(User, current.id)
    if not user or not user.is_active:
        raise ApiError(404, "User not found")
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(_: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    return db.scalars(select(User).order_by(User.id)).all()
