"""Fixtures: a real migrated PostgreSQL 16 schema, tenant seeds and a frozen clock."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

if not os.environ.get("DATABASE_URL"):
    raise RuntimeError(
        "DATABASE_URL must point at a PostgreSQL 16 database; run `sh scripts/test.sh` "
        "or export a DSN such as postgresql+psycopg://user:pass@127.0.0.1:5432/qa_2842"
    )

from app.core import get_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Lead  # noqa: E402

ORG = uuid.UUID("a0000000-0000-4000-8000-000000000001")
ORG_B = uuid.UUID("b0000000-0000-4000-8000-000000000002")
S1 = uuid.UUID("51000000-0000-4000-8000-000000000001")
S2 = uuid.UUID("52000000-0000-4000-8000-000000000002")
ME = uuid.UUID("e0000000-0000-4000-8000-000000000001")
OTHER = uuid.UUID("e0000000-0000-4000-8000-000000000002")
NOW = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)

PREFIX = uuid.UUID("d0000000-0000-4000-8000-000000000000")


def lead(index: int, **overrides: object) -> Lead:
    base: dict[str, object] = {
        "id": uuid.UUID(int=PREFIX.int + index),
        "org_id": ORG,
        "site_id": S1,
        "company_name": f"虚构企业{index:02d}有限公司",
        "contact_name": f"联系人{index:02d}",
        "mobile": f"1380000{index:04d}",
        "source": "website" if index % 2 else "referral",
        "initial_score": 40 + index * 2,
        "status": "assigned",
        "owner_user_id": ME,
        "follow_up_due_at": NOW + timedelta(hours=index),
        "created_at": NOW - timedelta(days=index),
        "deleted_at": None,
        "merged_into_id": None,
    }
    base.update(overrides)
    return Lead(**base)


def make_leads() -> list[Lead]:
    """16 rows: every view, every exclusion rule, a boundary case and a keyword target."""
    return [
        lead(1, status="new", owner_user_id=None, follow_up_due_at=None, created_at=NOW - timedelta(hours=1)),
        lead(2, status="recycled", owner_user_id=None, follow_up_due_at=None, site_id=S2,
             created_at=NOW - timedelta(hours=2)),
        lead(3, status="new", owner_user_id=None, follow_up_due_at=NOW + timedelta(hours=5),
             created_at=NOW - timedelta(hours=3)),
        lead(4, status="assigned", owner_user_id=ME, follow_up_due_at=NOW + timedelta(hours=2),
             created_at=NOW - timedelta(hours=4)),
        lead(5, status="contacting", owner_user_id=ME, follow_up_due_at=NOW - timedelta(hours=3),
             created_at=NOW - timedelta(hours=5)),
        lead(6, status="qualified", owner_user_id=ME, follow_up_due_at=NOW,
             created_at=NOW - timedelta(hours=6)),
        lead(7, status="assigned", owner_user_id=ME, follow_up_due_at=NOW - timedelta(seconds=1),
             created_at=NOW - timedelta(hours=7)),
        lead(8, status="assigned", owner_user_id=OTHER, follow_up_due_at=NOW - timedelta(hours=5),
             created_at=NOW - timedelta(hours=8)),
        lead(9, status="lost", owner_user_id=ME, follow_up_due_at=NOW - timedelta(days=2),
             created_at=NOW - timedelta(hours=9)),
        lead(10, status="new", owner_user_id=None, follow_up_due_at=NOW - timedelta(days=1),
             deleted_at=NOW - timedelta(days=1), created_at=NOW - timedelta(hours=10)),
        lead(11, status="new", owner_user_id=None, follow_up_due_at=NOW - timedelta(days=1),
             merged_into_id=uuid.UUID(int=PREFIX.int + 1), created_at=NOW - timedelta(hours=11)),
        lead(12, status="assigned", owner_user_id=ME, follow_up_due_at=NOW + timedelta(days=1),
             source="exhibition", company_name="澄海数字科技", contact_name="王澄",
             mobile="13800138000", created_at=NOW - timedelta(hours=12)),
        lead(13, org_id=ORG_B, status="new", owner_user_id=None, follow_up_due_at=None,
             created_at=NOW - timedelta(hours=13)),
        lead(14, status="recycled", owner_user_id=OTHER, follow_up_due_at=NOW - timedelta(days=3),
             created_at=NOW - timedelta(hours=14)),
        lead(15, status="new", owner_user_id=None, follow_up_due_at=NOW - timedelta(hours=1),
             site_id=S2, created_at=NOW - timedelta(hours=15)),
        lead(16, status="contacting", owner_user_id=ME, follow_up_due_at=None,
             created_at=NOW - timedelta(hours=16)),
    ]


@pytest.fixture(scope="session")
def engine() -> Engine:
    engine = get_engine()
    with engine.connect() as connection:
        exists = connection.execute(text("SELECT to_regclass('public.crm_lead')")).scalar_one()
    if exists is None:
        raise RuntimeError(
            "crm_lead is missing: run `sh scripts/test.sh`, which resets the schema and applies "
            "`alembic upgrade head` before pytest"
        )
    return engine


@pytest.fixture()
def clean(engine: Engine) -> Iterator[None]:
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE crm_lead"))
    yield


@pytest.fixture()
def seeded(engine: Engine, clean: None) -> None:
    from app.core import get_engine as _get_engine

    with _get_engine().begin() as connection:
        connection.execute(
            text(
                "INSERT INTO crm_lead (id, org_id, site_id, company_name, contact_name, mobile, source, "
                "initial_score, status, owner_user_id, follow_up_due_at, created_at, deleted_at, merged_into_id) "
                "VALUES (:_id, :org_id, :site_id, :company_name, :contact_name, :mobile, :source, "
                ":initial_score, :status, :owner_user_id, :follow_up_due_at, :created_at, :deleted_at, "
                ":merged_into_id)"
            ),
            [
                {
                    "_id": row.id,
                    "org_id": row.org_id,
                    "site_id": row.site_id,
                    "company_name": row.company_name,
                    "contact_name": row.contact_name,
                    "mobile": row.mobile,
                    "source": row.source,
                    "initial_score": row.initial_score,
                    "status": row.status,
                    "owner_user_id": row.owner_user_id,
                    "follow_up_due_at": row.follow_up_due_at,
                    "created_at": row.created_at,
                    "deleted_at": row.deleted_at,
                    "merged_into_id": row.merged_into_id,
                }
                for row in make_leads()
            ],
        )


@pytest.fixture()
def client(seeded: None) -> Iterator[TestClient]:
    with TestClient(create_app(lambda: NOW)) as test_client:
        yield test_client


def headers(org: uuid.UUID = ORG, user: uuid.UUID = ME) -> dict[str, str]:
    return {"X-Org-Id": str(org), "X-User-Id": str(user)}


def get(client: TestClient, **params: Any) -> Any:
    response = client.get("/api/crm/leads", params=params, headers=headers())
    assert response.status_code == 200, response.text
    return response.json()
