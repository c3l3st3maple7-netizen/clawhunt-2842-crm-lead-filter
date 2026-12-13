"""Acceptance criterion 2: the frozen-time boundary around "exactly now"."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import get_engine
from tests.conftest import ME, NOW, ORG, S1, get, headers


def insert_lead(index: int, **overrides: object) -> uuid.UUID:
    lead_id = uuid.UUID(int=uuid.UUID("c0000000-0000-4000-8000-000000000000").int + index)
    values: dict[str, object] = {
        "id": lead_id,
        "org_id": ORG,
        "site_id": S1,
        "company_name": f"边界企业{index}",
        "contact_name": f"边界联系人{index}",
        "mobile": f"1370000{index:04d}",
        "source": "manual",
        "initial_score": 50,
        "status": "assigned",
        "owner_user_id": ME,
        "follow_up_due_at": NOW,
        "created_at": NOW,
        "deleted_at": None,
        "merged_into_id": None,
    }
    values.update(overrides)
    with get_engine().begin() as connection:
        connection.execute(
            text(
                "INSERT INTO crm_lead (id, org_id, site_id, company_name, contact_name, mobile, source, "
                "initial_score, status, owner_user_id, follow_up_due_at, created_at, deleted_at, merged_into_id) "
                "VALUES (:_id, :org_id, :site_id, :company_name, :contact_name, :mobile, :source, "
                ":initial_score, :status, :owner_user_id, :follow_up_due_at, :created_at, :deleted_at, "
                ":merged_into_id)"
            ),
            {"_id": lead_id, **{k: v for k, v in values.items() if k != "id"}},
        )
    return lead_id


def overdue_ids(client: TestClient) -> set[str]:
    return {item["id"] for item in get(client, view="overdue", page_size=100)["items"]}


def test_due_exactly_now_is_not_overdue(client: TestClient) -> None:
    body = get(client, view="mine")
    boundary = next(item for item in body["items"] if datetime.fromisoformat(item["follow_up_due_at"]) == NOW)
    assert boundary["is_overdue"] is False
    assert boundary["due_in_minutes"] == 0
    assert boundary["id"] not in overdue_ids(client)


def test_one_second_earlier_is_overdue(client: TestClient) -> None:
    items = get(client, view="overdue")["items"]
    one_second = next(
        item for item in items if datetime.fromisoformat(item["follow_up_due_at"]) == NOW - timedelta(seconds=1)
    )
    assert one_second["is_overdue"] is True
    assert one_second["due_in_minutes"] == -1


def test_one_microsecond_either_side_of_now(client: TestClient) -> None:
    before = insert_lead(1, follow_up_due_at=NOW - timedelta(microseconds=1))
    after = insert_lead(2, follow_up_due_at=NOW + timedelta(microseconds=1))
    ids = overdue_ids(client)
    assert str(before) in ids
    assert str(after) not in ids


def test_fifty_nine_seconds_left_reads_as_zero_minutes_but_is_not_overdue(client: TestClient) -> None:
    soon = insert_lead(3, follow_up_due_at=NOW + timedelta(seconds=59))
    item = next(
        item for item in get(client, view="mine", page_size=100)["items"] if item["id"] == str(soon)
    )
    assert item["is_overdue"] is False
    assert item["due_in_minutes"] == 0


def test_sixty_seconds_left_reads_as_one_minute(client: TestClient) -> None:
    later = insert_lead(4, follow_up_due_at=NOW + timedelta(seconds=60))
    item = next(
        item for item in get(client, view="mine", page_size=100)["items"] if item["id"] == str(later)
    )
    assert item["due_in_minutes"] == 1


def test_any_overdue_lead_has_a_strictly_negative_minute_count(client: TestClient) -> None:
    insert_lead(5, follow_up_due_at=NOW - timedelta(microseconds=1))
    insert_lead(6, follow_up_due_at=NOW - timedelta(seconds=59))
    for item in get(client, view="overdue", page_size=100)["items"]:
        assert item["due_in_minutes"] <= -1


def test_a_lead_without_a_due_date_has_no_minute_count(client: TestClient) -> None:
    item = next(item for item in get(client, view="mine", page_size=100)["items"]
                if item["follow_up_due_at"] is None)
    assert item["due_in_minutes"] is None
    assert item["is_overdue"] is False


def test_the_frozen_clock_makes_two_requests_identical(client: TestClient) -> None:
    first = client.get("/api/crm/leads", params={"view": "overdue"}, headers=headers()).json()
    second = client.get("/api/crm/leads", params={"view": "overdue"}, headers=headers()).json()
    assert first == second


def test_boundary_uses_the_injected_clock_not_the_wall_clock(client: TestClient) -> None:
    """The frozen clock is 2026-12-12; a real 'now' would put every seeded lead in the past."""
    assert NOW.year == 2026 and NOW.tzinfo is not None
    assert get(client, view="mine")["total"] >= 5
    assert datetime(2026, 12, 12, 4, 0, tzinfo=UTC) == NOW
