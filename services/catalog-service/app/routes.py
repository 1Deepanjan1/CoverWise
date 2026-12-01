import re
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, require_admin

from .database import database
from .models import Category, Plan, Provider
from .schemas import CategoryOut, PlanCreate, PlanOut, PlanUpdate, ProviderOut

router = APIRouter(prefix="/catalog", tags=["catalog"])

SORTS = {
    "premium_asc": Plan.base_premium.asc(),
    "premium_desc": Plan.base_premium.desc(),
    "cover_desc": Plan.sum_insured.desc(),
    "rating": Provider.rating.desc(),
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(database.session)):
    counts = dict(
        db.execute(select(Plan.category_id, func.count()).where(Plan.is_active).group_by(Plan.category_id)).all()
    )
    return [
        CategoryOut(
            id=c.id, slug=c.slug, name=c.name, description=c.description, icon=c.icon, plan_count=counts.get(c.id, 0)
        )
        for c in db.scalars(select(Category).order_by(Category.id))
    ]


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(db: Session = Depends(database.session)):
    return db.scalars(select(Provider).order_by(Provider.name)).all()


@router.get("/plans", response_model=list[PlanOut])
def list_plans(
    category: str | None = Query(default=None, max_length=30),
    provider: str | None = Query(default=None, max_length=100),
    min_premium: float | None = Query(default=None, ge=0),
    max_premium: float | None = Query(default=None, ge=0),
    sort: Literal["premium_asc", "premium_desc", "cover_desc", "rating"] = "premium_asc",
    db: Session = Depends(database.session),
):
    stmt = select(Plan).join(Plan.category).join(Plan.provider).where(Plan.is_active)
    if category:
        stmt = stmt.where(Category.slug == category)
    if provider:
        stmt = stmt.where(Provider.slug == provider)
    if min_premium is not None:
        stmt = stmt.where(Plan.base_premium >= min_premium)
    if max_premium is not None:
        stmt = stmt.where(Plan.base_premium <= max_premium)
    return db.scalars(stmt.order_by(SORTS[sort], Plan.id)).unique().all()


@router.get("/plans/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: int, db: Session = Depends(database.session)):
    plan = db.get(Plan, plan_id)
    if not plan:
        raise ApiError(404, "Plan not found")
    return plan


@router.get("/admin/plans", response_model=list[PlanOut])
def admin_list_plans(_: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    return db.scalars(select(Plan).order_by(Plan.id)).unique().all()


@router.post("/plans", response_model=PlanOut, status_code=201)
def create_plan(body: PlanCreate, _: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    provider = db.get(Provider, body.provider_id)
    category = db.scalar(select(Category).where(Category.slug == body.category_slug))
    if not provider or not category:
        raise ApiError(400, "Unknown provider or category")
    if body.min_age > body.max_age:
        raise ApiError(400, "min_age cannot exceed max_age")
    data = body.model_dump(exclude={"provider_id", "category_slug"})
    slug = f"{slugify(provider.name)}-{slugify(body.name)}-{secrets.token_hex(2)}"
    plan = Plan(**data, provider_id=provider.id, category_id=category.id, slug=slug)
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


@router.put("/plans/{plan_id}", response_model=PlanOut)
def update_plan(
    plan_id: int, body: PlanUpdate, _: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)
):
    plan = db.get(Plan, plan_id)
    if not plan:
        raise ApiError(404, "Plan not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(plan, field, value)
    if plan.min_age > plan.max_age:
        raise ApiError(400, "min_age cannot exceed max_age")
    db.commit()
    db.refresh(plan)
    return plan


@router.delete("/plans/{plan_id}", response_model=PlanOut)
def deactivate_plan(plan_id: int, _: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    plan = db.get(Plan, plan_id)
    if not plan:
        raise ApiError(404, "Plan not found")
    plan.is_active = False  # soft delete: existing quotes/policies keep referencing it
    db.commit()
    db.refresh(plan)
    return plan
