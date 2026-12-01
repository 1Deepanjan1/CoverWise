"""Seed fictional admin and demo users. Passwords come from env (.env), never from code."""

import logging

from sqlalchemy import select

from coverwise_common import config
from coverwise_common.db import Database

from .models import User
from .passwords import hash_password

logger = logging.getLogger("auth.seed")


def seed(database: Database) -> None:
    accounts = [
        (config.env("ADMIN_EMAIL", "admin@coverwise.test"), config.env("ADMIN_PASSWORD"), "CoverWise Admin", "admin"),
        (config.env("DEMO_EMAIL", "demo@coverwise.test"), config.env("DEMO_PASSWORD"), "Asha Verma", "customer"),
    ]
    with database.SessionLocal() as db:
        for email, password, name, role in accounts:
            if not password:
                logger.warning("seed_user_skipped_no_password", extra={"role": role})
                continue
            if db.scalar(select(User).where(User.email == email.lower())):
                continue
            db.add(User(email=email.lower(), password_hash=hash_password(password), full_name=name, role=role))
            logger.info("seed_user_created", extra={"role": role})
        db.commit()
