from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin, require_internal

from .database import database
from .kyc_routes import kyc_locked
from .models import Customer
from .schemas import CustomerOut, CustomerUpdate, InternalCustomerCreate

router = APIRouter(prefix="/customers", tags=["customers"])
internal = APIRouter(prefix="/internal/customers", tags=["internal"], dependencies=[Depends(require_internal)])


def _get_or_create(db: Session, user_id: int, email: str = "", full_name: str = "") -> Customer:
    customer = db.scalar(select(Customer).where(Customer.user_id == user_id))
    if customer:
        return customer
    customer = Customer(user_id=user_id, email=email, full_name=full_name)
    db.add(customer)
    try:
        db.commit()
    except IntegrityError:  # created concurrently
        db.rollback()
        return db.scalar(select(Customer).where(Customer.user_id == user_id))
    db.refresh(customer)
    return customer


@router.get("/me", response_model=CustomerOut)
def get_me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    return _get_or_create(db, user.id, email=user.email)


@router.put("/me", response_model=CustomerOut)
def update_me(
    body: CustomerUpdate, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    customer = _get_or_create(db, user.id, email=user.email)
    changes = body.model_dump(exclude_unset=True)
    identity_change = any(f in changes and changes[f] != getattr(customer, f) for f in ("full_name", "date_of_birth"))
    if identity_change and kyc_locked(db, user.id):
        raise ApiError(
            409, "Name and date of birth can't be changed after KYC submission. Contact support.", "KYC_LOCKED"
        )
    for field, value in changes.items():
        setattr(customer, field, value)
    db.commit()
    db.refresh(customer)
    return customer


@router.get("", response_model=list[CustomerOut])
def list_customers(_: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    return db.scalars(select(Customer).order_by(Customer.id)).all()


@internal.post("", response_model=CustomerOut, status_code=201)
def create_internal(body: InternalCustomerCreate, db: Session = Depends(database.session)):
    customer = _get_or_create(db, body.user_id, body.email, body.full_name)
    if body.phone and not customer.phone:
        customer.phone = body.phone
        db.commit()
    return customer
