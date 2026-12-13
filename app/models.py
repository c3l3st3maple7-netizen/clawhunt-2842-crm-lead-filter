"""crm_lead table, its indexes and the value normalisers the API guarantees.

Storage contract enforced by the schema (and therefore testable with a real database):

* ``mobile`` holds digits only (an 11-digit mainland mobile, no ``+86``, no separators).
  The lookup side normalises the keyword, and a CHECK constraint refuses anything else, so
  "exact match after normalisation" cannot be broken by a caller that stores "+86 138-…".
* ``status`` is one of the six values the ticket names.
* ``initial_score`` is 0..100.
* ``follow_up_due_at`` is nullable: a lead nobody scheduled has no deadline, so it can be
  neither overdue nor "due in N minutes".
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core import Base

POOL_STATUSES: tuple[str, ...] = ("new", "recycled")
MINE_STATUSES: tuple[str, ...] = ("assigned", "contacting", "qualified")
OVERDUE_STATUSES: tuple[str, ...] = ("assigned", "contacting")
KNOWN_STATUSES: tuple[str, ...] = ("new", "recycled", "assigned", "contacting", "qualified", "lost")

_NON_DIGIT = re.compile(r"\D")


class Lead(Base):
    __tablename__ = "crm_lead"
    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'recycled', 'assigned', 'contacting', 'qualified', 'lost')",
            name="ck_lead_status",
        ),
        CheckConstraint("initial_score >= 0 AND initial_score <= 100", name="ck_lead_score_range"),
        CheckConstraint("mobile ~ '^[0-9]{6,20}$'", name="ck_lead_mobile_digits"),
        Index("ix_lead_org_status_due", "org_id", "status", "follow_up_due_at"),
        Index("ix_lead_org_created", "org_id", "created_at"),
        Index("ix_lead_org_owner_due", "org_id", "owner_user_id", "follow_up_due_at"),
        Index("ix_lead_org_site", "org_id", "site_id"),
        Index(
            "ix_lead_company_trgm",
            "company_name",
            postgresql_using="gin",
            postgresql_ops={"company_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_lead_contact_trgm",
            "contact_name",
            postgresql_using="gin",
            postgresql_ops={"contact_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    company_name: Mapped[str] = mapped_column(String(128), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(64), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    initial_score: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="new")
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    follow_up_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")


def normalize_mobile(value: str) -> str:
    """Reduce any mobile spelling to the digits the table stores.

    ``+86 138-0013-8000`` and ``8613800138000`` both become ``13800138000``; a value that is
    not a phone number at all simply loses its punctuation and matches nothing.
    """
    digits = _NON_DIGIT.sub("", value)
    if digits.startswith("0086") and len(digits) == 15:
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    return digits


def mask_mobile(value: str) -> str:
    """Keep the first three and the last four digits; never return a full number.

    Anything shorter than eight digits is masked entirely, because a "first 3 + last 4" rule
    would either overlap (reconstructing the value) or leave nothing hidden.
    """
    digits = normalize_mobile(value)
    if len(digits) < 8:
        return "***"
    return f"{digits[:3]}****{digits[-4:]}"


def due_in_minutes(due: datetime | None, now: datetime) -> int | None:
    """Whole minutes until the deadline, floored.

    Flooring keeps the invariant that matters for the ticket: an overdue lead is always
    negative (one second late is ``-1``), and a lead due exactly now is ``0``. Truncating
    toward zero would report a lead one second late as ``0``, which reads as "not yet late".
    """
    if due is None:
        return None
    return math.floor((due - now).total_seconds() / 60.0)
