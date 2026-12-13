"""Deterministic bulk seed used by acceptance criterion 3 and the load script.

50,000 fictional leads spread over 100 tenants (500 each). Every tenant gets 25 assigned
leads that are already overdue and 475 untouched ``new`` leads, so the overdue view selects
exactly 5% of one tenant's slice — the shape where a composite index earns its keep.
Nothing here resembles a real person: company and contact names are generated, and phone
numbers sit in the 139 range reserved for fiction in this repository.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.engine import Engine

BASE_UUID = uuid.UUID(int=0xE0000000000000000000000000000000)
TENANT_BASE = uuid.UUID(int=0xF0000000000000000000000000000000)
SITE = uuid.UUID("51000000-0000-4000-8000-000000000001")
NOW = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)

COPY_SQL = (
    "COPY crm_lead (id, org_id, site_id, company_name, contact_name, mobile, source, "
    "initial_score, status, owner_user_id, follow_up_due_at, created_at, amount_fen) FROM STDIN"
)


def seed_fifty_thousand(
    engine: Engine,
    *,
    org_id: uuid.UUID,
    orgs: int = 100,
    per_org: int = 500,
    overdue_per_org: int = 25,
) -> int:
    total = orgs * per_org
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute("TRUNCATE crm_lead")
        with cursor.copy(COPY_SQL) as copy:
            for index in range(total):
                tenant = index % orgs
                within = index // orgs
                overdue = within < overdue_per_org
                copy.write_row(
                    (
                        uuid.UUID(int=BASE_UUID.int + index),
                        org_id if tenant == 0 else uuid.UUID(int=TENANT_BASE.int + tenant),
                        SITE,
                        f"虚构企业{index:05d}有限公司",
                        f"联系人{index % 997:03d}",
                        f"139{index:08d}",
                        "website" if index % 2 else "referral",
                        index % 100,
                        "assigned" if overdue else "new",
                        uuid.UUID("e0000000-0000-4000-8000-000000000001") if overdue else None,
                        NOW - timedelta(minutes=37) if overdue else NOW + timedelta(days=3),
                        NOW - timedelta(days=within % 30),
                        0,
                    )
                )
        cursor.execute("ANALYZE crm_lead")
        raw.commit()
        cursor.close()
    finally:
        raw.close()
    return total
