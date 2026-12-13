"""``GET /api/crm/leads`` — application factory.

The factory takes a clock so the frozen-time acceptance test uses the same code path as
production; nothing here reads an environment flag to change behaviour under test.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.core import get_engine, to_utc, utc_now
from app.errors import ApiError, install_error_handlers
from app.iam import parse_principal
from app.leads import MAX_PAGE, LeadListParams, list_leads

INT4_MIN = -(2**31)
INT4_MAX = 2**31 - 1
MAX_MULTI_VALUES = 50
MAX_FILTER_VALUE_LENGTH = 32


def get_session() -> Iterator[Session]:
    session = Session(get_engine())
    try:
        yield session
    finally:
        session.close()


def _no_nul(name: str, value: str | None) -> str | None:
    """Refuse NUL bytes early.

    PostgreSQL text cannot hold 0x00, so a NUL that reaches a bind parameter raises a
    DataError and the caller sees a 500 for what is an input problem. Found by
    tests/test_fuzz.py.
    """
    if value is not None and "\x00" in value:
        raise ApiError(422, "validation_error", f"{name} must not contain NUL (0x00) bytes")
    return value


def _multi_value(values: list[str] | None, name: str) -> tuple[str, ...]:
    """Accept repeated parameters (``?status=a&status=b``) and the comma form (``a,b``)."""
    if not values:
        return ()
    collected: list[str] = []
    for value in values:
        for part in value.split(","):
            cleaned = _no_nul(name, part.strip())
            if cleaned:
                collected.append(cleaned)
    if len(collected) > MAX_MULTI_VALUES:
        raise ApiError(422, "validation_error", f"{name} accepts at most {MAX_MULTI_VALUES} values")
    too_long = [value for value in collected if len(value) > MAX_FILTER_VALUE_LENGTH]
    if too_long:
        raise ApiError(
            422,
            "validation_error",
            f"each {name} value must be at most {MAX_FILTER_VALUE_LENGTH} characters",
        )
    return tuple(dict.fromkeys(collected))


def create_app(clock: Callable[[], datetime] | None = None) -> FastAPI:
    app = FastAPI(
        title="S2-CRM-029 lead list",
        version=__version__,
        description="Pool / mine / overdue views over crm_lead, with facets and a whitelisted sort.",
    )
    app.state.clock = clock or utc_now
    install_error_handlers(app)

    @app.get("/healthz")
    def healthz(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
        session.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/api/crm/leads")
    def leads_endpoint(  # noqa: PLR0913 - one query object per documented parameter
        session: Annotated[Session, Depends(get_session)],
        x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
        x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
        view: Annotated[str | None, Query()] = None,
        status: Annotated[list[str] | None, Query()] = None,
        source: Annotated[list[str] | None, Query()] = None,
        owner_user_id: Annotated[str | None, Query()] = None,
        score_min: Annotated[int | None, Query(ge=INT4_MIN, le=INT4_MAX)] = None,
        score_max: Annotated[int | None, Query(ge=INT4_MIN, le=INT4_MAX)] = None,
        due_from: Annotated[datetime | None, Query()] = None,
        due_to: Annotated[datetime | None, Query()] = None,
        created_from: Annotated[datetime | None, Query()] = None,
        created_to: Annotated[datetime | None, Query()] = None,
        site_id: Annotated[uuid.UUID | None, Query()] = None,
        q: Annotated[str | None, Query(max_length=64)] = None,
        sort: Annotated[str | None, Query()] = None,
        page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        principal = parse_principal(x_org_id, x_user_id)
        view = _no_nul("view", view)
        owner_user_id = _no_nul("owner_user_id", owner_user_id)
        sort = _no_nul("sort", sort)
        q = _no_nul("q", q)
        now = to_utc(app.state.clock())
        params = LeadListParams(
            view=view or None,
            statuses=_multi_value(status, "status"),
            sources=_multi_value(source, "source"),
            owner_user_id=owner_user_id,
            score_min=score_min,
            score_max=score_max,
            due_from=due_from,
            due_to=due_to,
            created_from=created_from,
            created_to=created_to,
            site_id=site_id,
            q=q,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        return list_leads(session, principal.org_id, principal.user_id, params, now)

    return app


app = create_app()
