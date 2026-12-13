"""Query building for ``GET /api/crm/leads``.

Everything that can be decided by PostgreSQL is decided there: filtering, the facet
``GROUP BY``, the total ``count(*)`` and the page window (``LIMIT``/``OFFSET``). The previous
draft of this service read every matching row into Python twice per request and sliced the
list in memory, which turns one page into two sequential scans of the table and makes the
composite index in acceptance criterion 3 decorative. Only the page's rows leave the
database now.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.core import to_utc
from app.errors import ApiError
from app.models import (
    MINE_STATUSES,
    OVERDUE_STATUSES,
    POOL_STATUSES,
    Lead,
    due_in_minutes,
    mask_mobile,
    normalize_mobile,
)

SORT_FOLLOW_UP = "follow_up_due_at"
SORT_CREATED = "-created_at"
SORT_SCORE = "-initial_score"
ALLOWED_SORTS: tuple[str, ...] = (SORT_FOLLOW_UP, SORT_CREATED, SORT_SCORE)
ALLOWED_VIEWS: tuple[str, ...] = ("pool", "mine", "overdue")
LIKE_ESCAPE = "\\"
MAX_PAGE = 10_000_000


@dataclass(frozen=True)
class LeadListParams:
    """Validated request parameters (validation happens in ``main``)."""

    view: str | None = None
    statuses: tuple[str, ...] = field(default_factory=tuple)
    sources: tuple[str, ...] = field(default_factory=tuple)
    owner_user_id: str | None = None
    score_min: int | None = None
    score_max: int | None = None
    due_from: datetime | None = None
    due_to: datetime | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    site_id: uuid.UUID | None = None
    q: str | None = None
    sort: str | None = None
    page: int = 1
    page_size: int = 20


def resolve_sort(view: str | None, sort: str | None) -> str:
    """Default by view, then the whitelist. No SQL fragment from the caller reaches the query."""
    if sort is None:
        return SORT_FOLLOW_UP if view in ("mine", "overdue") else SORT_CREATED
    if sort not in ALLOWED_SORTS:
        raise ApiError(
            422,
            "invalid_sort",
            f"sort must be one of {list(ALLOWED_SORTS)}",
            allowed=list(ALLOWED_SORTS),
        )
    return sort


def _order_by(sort: str) -> tuple[ColumnElement[Any], ...]:
    """Whitelisted ordering, each with a unique tie-breaker.

    Without the ``id`` tie-breaker two rows that share a due date can swap between two
    requests, so page 2 repeats a row that page 1 already showed and drops another one.
    """
    if sort == SORT_FOLLOW_UP:
        return (Lead.follow_up_due_at.asc().nulls_last(), Lead.id.asc())
    if sort == SORT_SCORE:
        return (Lead.initial_score.desc(), Lead.created_at.desc(), Lead.id.asc())
    return (Lead.created_at.desc(), Lead.id.asc())


def _escape_like(value: str) -> str:
    """Escape LIKE metacharacters so ``%`` is a character, not "the whole table"."""
    return value.replace(LIKE_ESCAPE, LIKE_ESCAPE + LIKE_ESCAPE).replace("%", LIKE_ESCAPE + "%").replace(
        "_", LIKE_ESCAPE + "_"
    )


def _keyword_condition(keyword: str) -> ColumnElement[bool] | None:
    text = keyword.strip()
    if not text:
        return None
    conditions: list[ColumnElement[bool]] = []
    digits = normalize_mobile(text)
    if len(digits) == 11 and digits.isdigit():
        conditions.append(Lead.mobile == digits)
    pattern = f"%{_escape_like(text)}%"
    conditions.append(Lead.contact_name.ilike(pattern, escape=LIKE_ESCAPE))
    conditions.append(Lead.company_name.ilike(pattern, escape=LIKE_ESCAPE))
    # pg_trgm: tolerates a typo or a different character order the ILIKE cannot catch.
    conditions.append(func.similarity(Lead.contact_name, text) > 0.3)
    conditions.append(func.similarity(Lead.company_name, text) > 0.3)
    return or_(*conditions)


def _owner_condition(raw: str, user_id: uuid.UUID) -> ColumnElement[bool]:
    value = raw.strip()
    if value == "me":
        return Lead.owner_user_id == user_id
    if value == "none":
        return Lead.owner_user_id.is_(None)
    try:
        return Lead.owner_user_id == uuid.UUID(value)
    except ValueError as exc:
        # Before this guard a typo in a query string surfaced as a 500.
        raise ApiError(
            422,
            "invalid_owner_user_id",
            "owner_user_id must be 'me', 'none' or a UUID",
        ) from exc


def view_conditions(view: str | None, user_id: uuid.UUID, now: datetime) -> list[ColumnElement[bool]]:
    if view is None:
        return []
    if view == "pool":
        return [Lead.status.in_(POOL_STATUSES), Lead.owner_user_id.is_(None)]
    if view == "mine":
        return [Lead.owner_user_id == user_id, Lead.status.in_(MINE_STATUSES)]
    if view == "overdue":
        return [
            Lead.follow_up_due_at.is_not(None),
            Lead.follow_up_due_at < now,
            Lead.status.in_(OVERDUE_STATUSES),
        ]
    raise ApiError(422, "invalid_view", f"view must be one of {list(ALLOWED_VIEWS)}", allowed=list(ALLOWED_VIEWS))


def filter_conditions(params: LeadListParams, user_id: uuid.UUID) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if params.statuses:
        conditions.append(Lead.status.in_(params.statuses))
    if params.sources:
        conditions.append(Lead.source.in_(params.sources))
    if params.owner_user_id:
        conditions.append(_owner_condition(params.owner_user_id, user_id))
    if params.score_min is not None:
        conditions.append(Lead.initial_score >= params.score_min)
    if params.score_max is not None:
        conditions.append(Lead.initial_score <= params.score_max)
    if params.due_from is not None:
        conditions.append(Lead.follow_up_due_at >= to_utc(params.due_from))
    if params.due_to is not None:
        conditions.append(Lead.follow_up_due_at <= to_utc(params.due_to))
    if params.created_from is not None:
        conditions.append(Lead.created_at >= to_utc(params.created_from))
    if params.created_to is not None:
        conditions.append(Lead.created_at <= to_utc(params.created_to))
    if params.site_id is not None:
        conditions.append(Lead.site_id == params.site_id)
    if params.q:
        keyword = _keyword_condition(params.q)
        if keyword is not None:
            conditions.append(keyword)
    return conditions


def build_conditions(
    org_id: uuid.UUID, user_id: uuid.UUID, params: LeadListParams, now: datetime
) -> list[ColumnElement[bool]]:
    """Tenant scope + soft-delete/merge exclusion, then the view, then the filters."""
    return [
        Lead.org_id == org_id,
        Lead.deleted_at.is_(None),
        Lead.merged_into_id.is_(None),
        *view_conditions(params.view, user_id, now),
        *filter_conditions(params, user_id),
    ]


def build_items_statement(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    params: LeadListParams,
    now: datetime,
    sort: str,
) -> Select[Any]:
    return (
        select(Lead)
        .where(*build_conditions(org_id, user_id, params, now))
        .order_by(*_order_by(sort))
        .limit(params.page_size)
        .offset((params.page - 1) * params.page_size)
    )


def _serialise(lead: Lead, now: datetime) -> dict[str, Any]:
    due = lead.follow_up_due_at
    return {
        "id": str(lead.id),
        "company_name": lead.company_name,
        "contact_name": lead.contact_name,
        "mobile_masked": mask_mobile(lead.mobile),
        "source": lead.source,
        "initial_score": lead.initial_score,
        "status": lead.status,
        "owner_user_id": str(lead.owner_user_id) if lead.owner_user_id else None,
        "follow_up_due_at": to_utc(due).isoformat() if due is not None else None,
        "is_overdue": bool(due is not None and due < now),
        "due_in_minutes": due_in_minutes(due, now),
        "created_at": to_utc(lead.created_at).isoformat(),
    }


def list_leads(
    session: Session,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    params: LeadListParams,
    now: datetime,
) -> dict[str, Any]:
    conditions = build_conditions(org_id, user_id, params, now)
    sort = resolve_sort(params.view, params.sort)

    total = session.execute(select(func.count()).select_from(Lead).where(*conditions)).scalar_one()

    # Facets are counted under the same conditions as ``total`` (including the status
    # filter), so ``sum(facets.status.values()) == total`` always holds and a caller can
    # trust the numbers to describe the same result set.
    facet_rows = session.execute(
        select(Lead.status, func.count()).select_from(Lead).where(*conditions).group_by(Lead.status)
    ).all()

    rows = session.execute(build_items_statement(org_id, user_id, params, now, sort)).scalars().all()

    return {
        "items": [_serialise(row, now) for row in rows],
        "total": int(total),
        "page": params.page,
        "page_size": params.page_size,
        "facets": {"status": {status: int(count) for status, count in facet_rows}},
        "sort": sort,
    }
