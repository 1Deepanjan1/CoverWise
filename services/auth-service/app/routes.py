import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.http import call_service, notify
from coverwise_common.security import CurrentUser, create_access_token, get_current_user, require_admin

from .database import database
from .models import User
from .passwords import hash_password, verify_password
from .schemas import LoginRequest, RegisterRequest, TokenOut, UserOut

logger = logging.getLogger("auth")
router = APIRouter(prefix="/auth", tags=["auth"])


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
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(body.password, user.password_hash if user else None)
    if not user or not ok or not user.is_active:
        logger.info("login_failed")
        raise ApiError(401, "Invalid email or password")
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
