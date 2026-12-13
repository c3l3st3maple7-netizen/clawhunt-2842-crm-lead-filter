"""Filters: multi-value, ranges at their boundaries, tenant-scoped site and date windows."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from tests.conftest import ME, NOW, OTHER, PREFIX, S2, get


def test_score_range_is_inclusive_at_both_ends(client: TestClient) -> None:
    body = get(client, score_min=50, score_max=60)
    scores = sorted(item["initial_score"] for item in body["items"])
    assert scores[0] == 50 and scores[-1] == 58
    assert body["total"] == 5


def test_score_min_alone(client: TestClient) -> None:
    body = get(client, score_min=70, page_size=100)
    assert all(item["initial_score"] >= 70 for item in body["items"])
    assert body["total"] == 2


def test_source_multi_value(client: TestClient) -> None:
    assert get(client, source=["website"])["total"] == 6
    assert get(client, source=["referral"])["total"] == 6
    assert get(client, source=["exhibition"])["total"] == 1
    both = get(client, source=["website", "exhibition"])
    assert both["total"] == 7
    assert {item["source"] for item in both["items"]} == {"website", "exhibition"}


def test_status_multi_value_and_the_comma_form_agree(client: TestClient) -> None:
    repeated = get(client, status=["new", "recycled"])
    comma = get(client, status="new,recycled")
    assert repeated["total"] == comma["total"] == 5
    assert {item["status"] for item in repeated["items"]} == {"new", "recycled"}


def test_status_and_source_together_narrow_the_result(client: TestClient) -> None:
    body = get(client, status=["new", "recycled"], source=["website", "referral"])
    assert body["total"] == 5
    assert all(item["status"] in ("new", "recycled") for item in body["items"])


def test_an_unknown_status_filters_everything_out_instead_of_erroring(client: TestClient) -> None:
    body = get(client, status=["nonsense"])
    assert body["total"] == 0 and body["items"] == []


def test_owner_none_me_and_an_explicit_uuid(client: TestClient) -> None:
    unowned = get(client, owner_user_id="none")
    assert unowned["total"] == 4
    assert all(item["owner_user_id"] is None for item in unowned["items"])
    assert get(client, owner_user_id="me")["total"] == 7
    others = get(client, owner_user_id=str(OTHER))
    assert others["total"] == 2
    assert all(item["owner_user_id"] == str(OTHER) for item in others["items"])


def test_site_filter_is_scoped_to_the_tenant(client: TestClient) -> None:
    assert get(client, site_id=str(S2))["total"] == 2
    strangers_site = "52999999-0000-4000-8000-000000000009"
    assert get(client, site_id=strangers_site)["total"] == 0


def test_due_window_is_inclusive(client: TestClient) -> None:
    body = get(client, due_from=NOW.isoformat(), due_to=(NOW.isoformat()), page_size=100)
    assert body["total"] == 1
    assert body["items"][0]["follow_up_due_at"] == NOW.isoformat()


def test_due_window_returns_every_lead_due_within_it(client: TestClient) -> None:
    from datetime import timedelta

    body = get(
        client,
        due_from=(NOW - timedelta(hours=2)).isoformat(),
        due_to=(NOW + timedelta(hours=1)).isoformat(),
        page_size=100,
    )
    assert body["total"] == 3
    assert {item["id"] for item in body["items"]} == {
        str(uuid.UUID(int=PREFIX.int + 7)),
        str(uuid.UUID(int=PREFIX.int + 6)),
        str(uuid.UUID(int=PREFIX.int + 15)),
    }


def test_a_naive_datetime_is_read_as_utc(client: TestClient) -> None:
    aware = get(client, due_from=NOW.isoformat(), page_size=100)["total"]
    naive = get(client, due_from="2026-12-12T04:00:00", page_size=100)["total"]
    assert aware == naive


def test_created_window_is_inclusive_and_uses_utc(client: TestClient) -> None:
    from datetime import timedelta

    body = get(client, created_from=(NOW - timedelta(hours=4)).isoformat(), page_size=100)
    assert body["total"] == 4
    body_to = get(client, created_to=(NOW - timedelta(hours=3)).isoformat(), page_size=100)
    assert body_to["total"] == 11


def test_filters_stay_inside_the_tenant(client: TestClient) -> None:
    body = client.get(
        "/api/crm/leads",
        params={"owner_user_id": str(ME), "page_size": 100},
        headers={"X-Org-Id": "b0000000-0000-4000-8000-000000000002", "X-User-Id": str(ME)},
    ).json()
    assert body["total"] == 0
