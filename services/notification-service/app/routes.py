from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_internal
from coverwise_common.text import clean_text

from .database import database
from .models import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])
internal = APIRouter(prefix="/internal/notifications", tags=["internal"], dependencies=[Depends(require_internal)])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    title: str
    message: str
    reference: str | None
    is_read: bool
    created_at: datetime


class NotificationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)
    type: str = Field(min_length=2, max_length=40, pattern=r"^[A-Z_]+$")
    title: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    reference: str | None = Field(default=None, max_length=60)


@router.get("", response_model=list[NotificationOut])
def list_mine(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    stmt = select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(100)
    return db.scalars(stmt).all()


@router.get("/unread-count")
def unread_count(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    count = db.scalar(
        select(func.count()).select_from(Notification).where(Notification.user_id == user.id, ~Notification.is_read)
    )
    return {"count": count or 0}


@router.post("/read-all")
def read_all(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    result = db.execute(
        update(Notification).where(Notification.user_id == user.id, ~Notification.is_read).values(is_read=True)
    )
    db.commit()
    return {"updated": result.rowcount}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    n = db.get(Notification, notification_id)
    if not n or n.user_id != user.id:
        raise ApiError(404, "Notification not found")
    n.is_read = True
    db.commit()
    return n


@internal.post("", response_model=NotificationOut, status_code=201)
def create(body: NotificationCreate, db: Session = Depends(database.session)):
    n = Notification(
        user_id=body.user_id,
        type=body.type,
        title=clean_text(body.title),
        message=clean_text(body.message),
        reference=body.reference,
    )
    db.add(n)
    db.commit()
    db.refresh(n)
    return n
