"""Tenant isolation, soft-delete/merge exclusion, masking and concurrent readers."""

from __future__ import annotations

import re
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import get_engine
from app.main import create_app
from tests.conftest import ME, NOW, ORG, ORG_B, PREFIX, get, headers

ITEM_KEYS = {
    "id",
    "company_name",
    "contact_name",
    "mobile_masked",
    "source",
    "initial_score",
    "status",
    "owner_user_id",
    "follow_up_due_at",
    "is_overdue",
    "due_in_minutes",
    "created_at",
}


def test_each_tenant_sees_only_its_own_rows(client: TestClient) -> None:
    mine = client.get("/api/crm/leads", params={"page_size": 100}, headers=headers()).json()
    other = client.get(
        "/api/crm/leads", params={"page_size": 100}, headers=headers(org=ORG_B)
    ).json()
    assert mine["total"] == 13
    assert other["total"] == 1
    mine_ids = {item["id"] for item in mine["items"]}
    other_ids = {item["id"] for item in other["items"]}
    assert not mine_ids & other_ids
    assert str(ORG) != str(ORG_B)


def test_soft_deleted_and_merged_rows_never_appear_anywhere(client: TestClient) -> None:
    body = get(client, page_size=100)
    ids = {item["id"] for item in body["items"]}
    deleted_id = str(uuid.UUID(int=PREFIX.int + 10))
    merged_id = str(uuid.UUID(int=PREFIX.int + 11))
    assert deleted_id not in ids and merged_id not in ids
    assert body["total"] == len(ids) == 13
    assert sum(body["facets"]["status"].values()) == body["total"]


def test_total_and_facets_count_the_same_set(client: TestClient) -> None:
    for params in ({"view": "pool"}, {"view": "mine"}, {"view": "overdue"}, {}, {"source": ["website"]}):
        body = get(client, page_size=100, **params)
        assert sum(body["facets"]["status"].values()) == body["total"], params


def test_every_item_has_exactly_the_documented_fields(client: TestClient) -> None:
    for item in get(client, page_size=100)["items"]:
        assert set(item) == ITEM_KEYS


def test_no_full_mobile_number_is_ever_returned(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"page_size": 100}, headers=headers())
    assert "13800138000" not in response.text
    assert "1380000012" not in response.text
    for item in response.json()["items"]:
        assert "mobile" not in item
        assert re.fullmatch(r"\d{3}\*{4}\d{4}", item["mobile_masked"]), item["mobile_masked"]


def test_masking_keeps_three_leading_and_four_trailing_digits(client: TestClient) -> None:
    item = next(item for item in get(client, q="13800138000")["items"])
    assert item["mobile_masked"] == "138****8000"


def test_a_lead_with_an_unexpectedly_short_number_is_fully_masked() -> None:
    from app.models import mask_mobile

    assert mask_mobile("12345") == "***"
    assert mask_mobile("") == "***"
    assert mask_mobile("1234567") == "***"
    assert mask_mobile("12345678") == "123****5678"


def test_concurrent_readers_never_see_another_tenant(client: TestClient) -> None:
    """Eight readers alternate between two tenants; every body must stay inside its tenant."""
    org_ids: dict[str, set[str]] = {str(ORG): set(), str(ORG_B): set()}
    with get_engine().connect() as connection:
        org_ids[str(ORG)] = {
            str(row[0]) for row in connection.execute(text("SELECT id FROM crm_lead WHERE org_id = :o"), {"o": ORG})
        }
        org_ids[str(ORG_B)] = {
            str(row[0])
            for row in connection.execute(text("SELECT id FROM crm_lead WHERE org_id = :o"), {"o": ORG_B})
        }

    def reader(index: int) -> tuple[str, set[str]]:
        org = ORG if index % 2 == 0 else ORG_B
        with TestClient(create_app(lambda: NOW)) as local:
            body = local.get(
                "/api/crm/leads", params={"page_size": 100}, headers=headers(org=org, user=ME)
            ).json()
        return str(org), {item["id"] for item in body["items"]}

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reader, range(16)))

    for org, ids in results:
        assert ids <= org_ids[org], "a reader saw a row from another tenant"
