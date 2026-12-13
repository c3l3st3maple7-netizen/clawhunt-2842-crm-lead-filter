"""Acceptance criterion 1: the three views, each with more than two cases."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from tests.conftest import ME, NOW, OTHER, PREFIX, S2, get


def test_pool_is_unowned_new_and_recycled(client: TestClient) -> None:
    body = get(client, view="pool")
    assert body["total"] == 4
    assert {item["status"] for item in body["items"]} <= {"new", "recycled"}
    assert all(item["owner_user_id"] is None for item in body["items"])


def test_pool_excludes_a_recycled_lead_that_has_an_owner(client: TestClient) -> None:
    ids = {item["id"] for item in get(client, view="pool")["items"]}
    assert str(uuid.UUID(int=PREFIX.int + 14)) not in ids


def test_pool_respects_the_site_filter(client: TestClient) -> None:
    body = get(client, view="pool", site_id=str(S2))
    assert body["total"] == 2
    assert {item["status"] for item in body["items"]} == {"new", "recycled"}


def test_mine_is_owned_work_in_progress(client: TestClient) -> None:
    body = get(client, view="mine")
    assert body["total"] == 6
    assert all(item["owner_user_id"] == str(ME) for item in body["items"])
    assert {item["status"] for item in body["items"]} == {"assigned", "contacting", "qualified"}
    assert body["sort"] == "follow_up_due_at"


def test_mine_never_contains_another_agents_lead(client: TestClient) -> None:
    body = get(client, view="mine")
    assert all(item["owner_user_id"] != str(OTHER) for item in body["items"])


def test_mine_orders_by_due_date_and_puts_a_lead_without_a_due_date_last(client: TestClient) -> None:
    items = get(client, view="mine")["items"]
    dues = [item["follow_up_due_at"] for item in items]
    assert dues[:5] == sorted(dues[:5])
    assert dues[-1] is None


def test_overdue_is_due_in_the_past_and_still_open(client: TestClient) -> None:
    body = get(client, view="overdue")
    assert body["total"] == 3
    assert all(item["is_overdue"] for item in body["items"])
    assert all(item["due_in_minutes"] < 0 for item in body["items"])
    assert {item["status"] for item in body["items"]} == {"assigned", "contacting"}


def test_overdue_excludes_lost_leads_even_though_their_date_passed(client: TestClient) -> None:
    statuses = {item["status"] for item in get(client, view="overdue")["items"]}
    assert "lost" not in statuses


def test_overdue_is_org_wide_and_combines_with_owner_filter(client: TestClient) -> None:
    every_agent = get(client, view="overdue")
    assert {item["owner_user_id"] for item in every_agent["items"]} == {str(ME), str(OTHER)}
    only_mine = get(client, view="overdue", owner_user_id="me")
    assert only_mine["total"] == 2
    assert all(item["owner_user_id"] == str(ME) for item in only_mine["items"])


def test_views_combine_with_other_filters(client: TestClient) -> None:
    assert get(client, view="pool", source="referral")["total"] == 1
    assert get(client, view="mine", status=["qualified"])["total"] == 1
    matched = get(client, view="overdue", q="虚构企业05", page_size=100)
    assert str(uuid.UUID(int=PREFIX.int + 5)) in {item["id"] for item in matched["items"]}


def test_no_view_returns_every_non_deleted_lead_of_the_tenant(client: TestClient) -> None:
    body = get(client, page_size=100)
    assert body["total"] == 13
    assert body["sort"] == "-created_at"
    assert body["items"][0]["id"] == str(uuid.UUID(int=PREFIX.int + 1))
    _ = NOW
