"""No input shape may reach the client as a 500.

Every parameter gets the awkward values an integrator actually sends: empty, blank, far too
long, negative, float where an int belongs, int4 overflow, booleans, JSON literals, a
malformed date, a malformed UUID, LIKE metacharacters, a SQL fragment and an emoji. A 4xx is
a documented answer; a 5xx is a bug.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import headers

PARAMETERS = (
    "view",
    "status",
    "source",
    "owner_user_id",
    "score_min",
    "score_max",
    "due_from",
    "due_to",
    "created_from",
    "created_to",
    "site_id",
    "q",
    "sort",
    "page",
    "page_size",
)

VALUES = (
    "",
    " ",
    "x" * 300,
    "-1",
    "0",
    "2147483648",
    "-2147483649",
    "99999999999999999999",
    "1.5",
    "true",
    "[]",
    "{}",
    "2026-13-40",
    "not-a-uuid",
    "%",
    "_",
    "'; DROP TABLE crm_lead; --",
    "😀",
    "\u0000",
)


@pytest.mark.parametrize("parameter", PARAMETERS)
def test_no_parameter_value_produces_a_server_error(client: TestClient, parameter: str) -> None:
    failures = []
    for value in VALUES:
        response = client.get("/api/crm/leads", params={parameter: value}, headers=headers())
        if response.status_code >= 500:
            failures.append((value, response.status_code, response.text[:200]))
        assert response.status_code in (200, 400, 401, 404, 422), (parameter, value, response.status_code)
    assert failures == [], failures


def test_every_parameter_at_once_with_hostile_values(client: TestClient) -> None:
    params = {
        "view": "overdue",
        "status": "assigned,contacting",
        "source": "website,referral",
        "owner_user_id": "me",
        "score_min": "0",
        "score_max": "100",
        "due_from": "2026-01-01T00:00:00Z",
        "due_to": "2027-01-01T00:00:00Z",
        "created_from": "2026-01-01T00:00:00Z",
        "created_to": "2027-01-01T00:00:00Z",
        "site_id": "51000000-0000-4000-8000-000000000001",
        "q": "%_%",
        "sort": "-initial_score",
        "page": "3",
        "page_size": "100",
    }
    response = client.get("/api/crm/leads", params=params, headers=headers())
    assert response.status_code == 200
    assert response.json()["items"] == []
