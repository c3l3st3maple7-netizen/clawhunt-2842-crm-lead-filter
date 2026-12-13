"""Acceptance criterion 3: the overdue plan over 50,000 rows hits the composite index."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Engine

from app.leads import LeadListParams, build_items_statement
from app.main import create_app
from tests.conftest import ME, NOW, ORG, get
from tests.seed_50k import seed_fifty_thousand


@pytest.fixture(scope="module")
def bulk(engine: Engine) -> Iterator[None]:
    seed_fifty_thousand(engine, org_id=ORG)
    yield
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE crm_lead"))


@pytest.fixture()
def bulk_client(bulk: None) -> Iterator[TestClient]:
    """A client over the 50,000-row data set: the ``client`` fixture re-seeds 16 rows."""
    with TestClient(create_app(lambda: NOW)) as test_client:
        yield test_client


def overdue_sql() -> str:
    statement = build_items_statement(
        ORG, ME, LeadListParams(view="overdue"), NOW, "follow_up_due_at"
    )
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_ac3_explain_overdue_uses_the_composite_index(engine: Engine, bulk: None) -> None:
    sql = overdue_sql()
    with engine.connect() as connection:
        plan_lines = [row[0] for row in connection.execute(text(f"EXPLAIN {sql}")).fetchall()]
    plan = "\n".join(plan_lines)
    print("\n--- SQL ---\n" + sql)
    print("\n--- EXPLAIN ---\n" + plan)

    assert "ix_lead_org_status_due" in plan, plan
    index_cond = next(line for line in plan_lines if "Index Cond" in line)
    assert "follow_up_due_at" in index_cond, plan
    assert "status" in index_cond, plan
    assert "Seq Scan" not in plan, plan


def test_the_page_window_is_pushed_into_sql(engine: Engine, bulk: None) -> None:
    sql = overdue_sql().upper()
    assert "LIMIT" in sql and "OFFSET" in sql
    assert "SELECT count" not in sql.lower()


def test_over_fifty_thousand_rows_the_answer_is_still_one_page(bulk_client: TestClient) -> None:
    started = time.perf_counter()
    body = get(bulk_client, view="overdue", page_size=20)
    elapsed = time.perf_counter() - started
    assert body["total"] == 25
    assert len(body["items"]) == 20
    assert elapsed < 1.5, f"one page took {elapsed:.2f}s over 50,000 rows"
    print(f"50000-row page: {elapsed * 1000:.0f} ms")


def test_facets_and_total_agree_over_fifty_thousand_rows(bulk_client: TestClient) -> None:
    body = get(bulk_client, view="pool", page_size=1)
    assert body["total"] == 475
    assert body["facets"]["status"] == {"new": 475}
    assert len(body["items"]) == 1


def test_page_two_differs_from_page_one(bulk_client: TestClient) -> None:
    first = {item["id"] for item in get(bulk_client, view="overdue", page_size=10, page=1)["items"]}
    second = {item["id"] for item in get(bulk_client, view="overdue", page_size=10, page=2)["items"]}
    assert len(first) == 10 and len(second) == 10
    assert not first & second
