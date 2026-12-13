"""Sorting and pagination: whitelist, defaults, determinism across pages."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import get_engine
from tests.conftest import NOW, ORG, S1, get, headers


def test_default_sort_by_view(client: TestClient) -> None:
    assert get(client, view="mine")["sort"] == "follow_up_due_at"
    assert get(client, view="overdue")["sort"] == "follow_up_due_at"
    assert get(client, view="pool")["sort"] == "-created_at"
    assert get(client)["sort"] == "-created_at"


def test_sort_by_score_descending(client: TestClient) -> None:
    items = get(client, sort="-initial_score", page_size=100)["items"]
    scores = [item["initial_score"] for item in items]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == 72


def test_sort_by_due_date_puts_leads_without_a_deadline_last(client: TestClient) -> None:
    items = get(client, sort="follow_up_due_at", page_size=100)["items"]
    dues = [item["follow_up_due_at"] for item in items]
    first_none = dues.index(next(value for value in dues if value is None))
    assert all(value is None for value in dues[first_none:])
    assert all(value is not None for value in dues[:first_none])


def test_sort_whitelist_rejects_any_other_column(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"sort": "company_name"}, headers=headers())
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "invalid_sort"
    assert body["allowed"] == ["follow_up_due_at", "-created_at", "-initial_score"]


def test_sort_whitelist_rejects_a_sql_fragment(client: TestClient) -> None:
    response = client.get(
        "/api/crm/leads", params={"sort": "created_at; DROP TABLE crm_lead"}, headers=headers()
    )
    assert response.status_code == 422
    with get_engine().connect() as connection:
        assert connection.execute(text("SELECT to_regclass('public.crm_lead')")).scalar_one() is not None


def test_page_size_bounds(client: TestClient) -> None:
    assert len(get(client, page_size=1)["items"]) == 1
    assert len(get(client, page_size=100)["items"]) == 13
    assert client.get("/api/crm/leads", params={"page_size": 101}, headers=headers()).status_code == 422
    assert client.get("/api/crm/leads", params={"page_size": 0}, headers=headers()).status_code == 422
    assert client.get("/api/crm/leads", params={"page": 0}, headers=headers()).status_code == 422


def test_page_beyond_the_end_is_an_empty_page_with_the_real_total(client: TestClient) -> None:
    body = get(client, page=99, page_size=20)
    assert body["items"] == []
    assert body["total"] == 13
    assert body["page"] == 99


def test_offset_matches_a_larger_page_slice(client: TestClient) -> None:
    wide = [item["id"] for item in get(client, page_size=10, page=1)["items"]]
    second = [item["id"] for item in get(client, page_size=5, page=2)["items"]]
    assert second == wide[5:10]


def test_paging_through_ties_neither_repeats_nor_drops_a_row(clean: None, client: TestClient) -> None:
    """30 rows with the same created_at, due date and score: only the id tie-breaker separates them."""
    rows = []
    for index in range(30):
        rows.append(
            {
                "_id": uuid.UUID(int=uuid.UUID("f0000000-0000-4000-8000-000000000000").int + index),
                "org_id": ORG,
                "site_id": S1,
                "company_name": f"同批企业{index:02d}",
                "contact_name": f"同批联系人{index:02d}",
                "mobile": f"1360000{index:04d}",
                "source": "campaign",
                "initial_score": 50,
                "status": "new",
                "owner_user_id": None,
                "follow_up_due_at": None,
                "created_at": NOW,
                "deleted_at": None,
                "merged_into_id": None,
            }
        )
    with get_engine().begin() as connection:
        connection.execute(
            text(
                "INSERT INTO crm_lead (id, org_id, site_id, company_name, contact_name, mobile, source, "
                "initial_score, status, owner_user_id, follow_up_due_at, created_at, deleted_at, merged_into_id) "
                "VALUES (:_id, :org_id, :site_id, :company_name, :contact_name, :mobile, :source, "
                ":initial_score, :status, :owner_user_id, :follow_up_due_at, :created_at, :deleted_at, :merged_into_id)"
            ),
            rows,
        )
    seen: list[str] = []
    for page in (1, 2, 3, 4, 5):
        seen.extend(
            item["id"]
            for item in get(client, view="pool", source="campaign", page=page, page_size=7)["items"]
        )
    assert len(seen) == 30
    assert len(set(seen)) == 30


def test_a_lead_list_page_is_a_stable_prefix_across_sorts(client: TestClient) -> None:
    for sort in ("-created_at", "-initial_score", "follow_up_due_at"):
        first = [item["id"] for item in get(client, sort=sort, page=1, page_size=5)["items"]]
        again = [item["id"] for item in get(client, sort=sort, page=1, page_size=5)["items"]]
        assert first == again
        assert len(first) == 5


def test_created_at_is_iso8601_with_a_zone(client: TestClient) -> None:
    item = get(client, page_size=1)["items"][0]
    parsed = datetime.fromisoformat(item["created_at"])
    assert parsed.tzinfo is not None
