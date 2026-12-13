"""Keyword search: normalised phone exact match, name/company substring, trigram tolerance."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core import get_engine
from tests.conftest import PREFIX, get

TARGET = uuid.UUID(int=PREFIX.int + 12)


def test_a_full_phone_matches_whichever_way_it_is_written(client: TestClient) -> None:
    for keyword in ("13800138000", "+86 138-0013-8000", "8613800138000", "138-0013-8000", "0086 138 0013 8000"):
        body = get(client, q=keyword)
        assert body["total"] == 1, keyword
        assert body["items"][0]["id"] == str(TARGET)


def test_a_partial_phone_does_not_match_by_prefix(client: TestClient) -> None:
    body = get(client, q="1380013")
    assert body["total"] == 0


def test_company_name_substring(client: TestClient) -> None:
    body = get(client, q="澄海数字")
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(TARGET)


def test_contact_name_substring(client: TestClient) -> None:
    assert get(client, q="王澄")["total"] == 1
    # The seeded contact names differ only in two digits, so similarity() legitimately also
    # returns their neighbours; the substring hit must still be in the answer.
    ids = {item["id"] for item in get(client, q="联系人07", page_size=100)["items"]}
    assert str(uuid.UUID(int=PREFIX.int + 7)) in ids


def cjk_trigrams_available(engine: Engine) -> bool:
    with engine.connect() as connection:
        return bool(connection.execute(text("SELECT show_trgm('澄海数字科技')")).scalar_one())


def test_trigram_tolerates_a_different_character(client: TestClient, engine: Engine) -> None:
    """A one-character typo (科 -> 料) is not a substring, so only similarity() can find it."""
    if not cjk_trigrams_available(engine):
        pytest.skip(
            "this cluster's LC_CTYPE cannot tokenise CJK in pg_trgm (show_trgm is empty); "
            "the ILIKE branch still answers substring queries, see README deployment notes"
        )
    body = get(client, q="澄海数字料技")
    ids = {item["id"] for item in body["items"]}
    assert str(TARGET) in ids


def test_percent_sign_is_a_character_not_a_wildcard(client: TestClient) -> None:
    for keyword in ("%", "%%", "虚构%", "00%"):
        assert get(client, q=keyword)["total"] == 0, keyword


def test_underscore_is_a_character_not_a_wildcard(client: TestClient) -> None:
    assert get(client, q="_")["total"] == 0
    assert get(client, q="____")["total"] == 0


def test_like_metacharacters_are_escaped_before_the_pattern_is_built() -> None:
    from app.leads import _escape_like

    assert _escape_like("100%_ok") == "100\\%\\_ok"
    assert _escape_like("back\\slash") == "back\\\\slash"


def test_a_blank_keyword_does_not_filter(client: TestClient) -> None:
    assert get(client, q="   ")["total"] == 13


def test_injection_shaped_keyword_is_parameterised(client: TestClient) -> None:
    body = get(client, q="'; DROP TABLE crm_lead; --")
    assert body["total"] == 0
    with get_engine().connect() as connection:
        assert connection.execute(text("SELECT to_regclass('public.crm_lead')")).scalar_one() is not None


def test_keyword_longer_than_64_characters_is_refused(client: TestClient) -> None:
    response = client.get(
        "/api/crm/leads",
        params={"q": "澄" * 65},
        headers={"X-Org-Id": "a0000000-0000-4000-8000-000000000001",
                 "X-User-Id": "e0000000-0000-4000-8000-000000000001"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_keyword_combines_with_a_view(client: TestClient) -> None:
    assert get(client, view="mine", q="澄海")["total"] == 1
    assert get(client, view="pool", q="澄海")["total"] == 0
