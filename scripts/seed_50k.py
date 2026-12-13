"""Load 50,000 fictional leads and print the plan for the app's own overdue query.

    DATABASE_URL=postgresql+psycopg://... python3 scripts/seed_50k.py

The statement that is explained is compiled from ``app.leads.build_items_statement``, so the
plan belongs to the query the endpoint actually runs (LIMIT/OFFSET included) instead of a
hand-written lookalike.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.dialects import postgresql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import get_engine  # noqa: E402
from app.leads import LeadListParams, build_items_statement  # noqa: E402
from tests.seed_50k import seed_fifty_thousand  # noqa: E402

ORG = "a0000000-0000-4000-8000-000000000001"
USER = "e0000000-0000-4000-8000-000000000001"
NOW = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)


def main() -> int:
    import uuid

    engine = get_engine()
    rows = seed_fifty_thousand(engine, org_id=uuid.UUID(ORG))
    print(f"seeded {rows} rows across 100 tenants")

    statement = build_items_statement(
        uuid.UUID(ORG), uuid.UUID(USER), LeadListParams(view="overdue"), NOW, "follow_up_due_at"
    )
    sql = str(
        statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    print("\n--- SQL the endpoint sends for view=overdue ---\n")
    print(sql)

    with engine.connect() as connection:
        plan = connection.execute(text(f"EXPLAIN (ANALYZE, BUFFERS) {sql}")).fetchall()
    print("\n--- EXPLAIN (ANALYZE, BUFFERS) ---\n")
    for (line,) in plan:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
