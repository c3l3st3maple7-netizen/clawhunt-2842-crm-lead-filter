"""Failure paths: every one of them is a documented status code with one body shape."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import ORG, get, headers


def envelope(response: Any) -> dict:
    body = response.json()
    assert set(body) == {"error"}, body
    assert {"code", "message"} <= set(body["error"])
    return body["error"]


def test_missing_identity_is_401(client: TestClient) -> None:
    response = client.get("/api/crm/leads")
    assert response.status_code == 401
    assert envelope(response)["code"] == "unauthenticated"


def test_only_one_identity_header_is_401(client: TestClient) -> None:
    response = client.get("/api/crm/leads", headers={"X-Org-Id": str(ORG)})
    assert response.status_code == 401
    assert envelope(response)["code"] == "unauthenticated"


def test_a_malformed_identity_is_422_not_a_500(client: TestClient) -> None:
    response = client.get("/api/crm/leads", headers={"X-Org-Id": "org-a", "X-User-Id": "me"})
    assert response.status_code == 422
    assert envelope(response)["code"] == "invalid_identity"


def test_an_unknown_view_is_422_instead_of_silently_returning_everything(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"view": "everything"}, headers=headers())
    assert response.status_code == 422
    body = envelope(response)
    assert body["code"] == "invalid_view"
    assert body["allowed"] == ["pool", "mine", "overdue"]


def test_a_malformed_owner_id_is_422_not_a_500(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"owner_user_id": "the-sales-guy"}, headers=headers())
    assert response.status_code == 422
    assert envelope(response)["code"] == "invalid_owner_user_id"


def test_a_malformed_site_id_is_422(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"site_id": "site-1"}, headers=headers())
    assert response.status_code == 422
    assert envelope(response)["code"] == "validation_error"


def test_a_malformed_date_is_422(client: TestClient) -> None:
    for name in ("due_from", "due_to", "created_from", "created_to"):
        response = client.get("/api/crm/leads", params={name: "yesterday"}, headers=headers())
        assert response.status_code == 422, name
        assert envelope(response)["code"] == "validation_error"


def test_a_score_outside_int4_is_422_not_a_500(client: TestClient) -> None:
    for value in (2**31, -(2**31) - 1, 10**30):
        response = client.get("/api/crm/leads", params={"score_min": value}, headers=headers())
        assert response.status_code == 422, value
        assert envelope(response)["code"] == "validation_error"


def test_too_many_multi_values_is_422(client: TestClient) -> None:
    response = client.get(
        "/api/crm/leads", params={"status": [f"s{index}" for index in range(51)]}, headers=headers()
    )
    assert response.status_code == 422
    assert envelope(response)["code"] == "validation_error"


def test_a_very_long_filter_value_is_422(client: TestClient) -> None:
    response = client.get("/api/crm/leads", params={"source": "x" * 33}, headers=headers())
    assert response.status_code == 422
    assert envelope(response)["code"] == "validation_error"


def test_an_unknown_route_uses_the_same_envelope(client: TestClient) -> None:
    response = client.get("/api/crm/leadz")
    assert response.status_code == 404
    assert envelope(response)["code"] == "http_404"


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_a_valid_request_returns_200_with_the_documented_top_level_keys(client: TestClient) -> None:
    response = client.get("/api/crm/leads", headers=headers())
    assert response.status_code == 200
    assert set(response.json()) == {"items", "total", "page", "page_size", "facets", "sort"}
    _ = get
