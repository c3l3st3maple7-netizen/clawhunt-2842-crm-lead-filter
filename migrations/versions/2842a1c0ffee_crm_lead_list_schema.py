"""crm_lead: the lead list schema (S2-CRM-029)

Revision ID: 2842a1c0ffee
Revises:
Create Date: 2026-12-12 09:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2842a1c0ffee"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "crm_lead",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(length=128), nullable=False),
        sa.Column("contact_name", sa.String(length=64), nullable=False),
        sa.Column("mobile", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("initial_score", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="new", nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("follow_up_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("amount_fen", sa.BigInteger(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "status IN ('new', 'recycled', 'assigned', 'contacting', 'qualified', 'lost')",
            name="ck_lead_status",
        ),
        sa.CheckConstraint("initial_score >= 0 AND initial_score <= 100", name="ck_lead_score_range"),
        sa.CheckConstraint("mobile ~ '^[0-9]{6,20}$'", name="ck_lead_mobile_digits"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lead_org_status_due", "crm_lead", ["org_id", "status", "follow_up_due_at"])
    op.create_index("ix_lead_org_created", "crm_lead", ["org_id", "created_at"])
    op.create_index("ix_lead_org_owner_due", "crm_lead", ["org_id", "owner_user_id", "follow_up_due_at"])
    op.create_index("ix_lead_org_site", "crm_lead", ["org_id", "site_id"])
    op.create_index(
        "ix_lead_company_trgm",
        "crm_lead",
        ["company_name"],
        postgresql_using="gin",
        postgresql_ops={"company_name": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_lead_contact_trgm",
        "crm_lead",
        ["contact_name"],
        postgresql_using="gin",
        postgresql_ops={"contact_name": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_lead_contact_trgm", table_name="crm_lead")
    op.drop_index("ix_lead_company_trgm", table_name="crm_lead")
    op.drop_index("ix_lead_org_site", table_name="crm_lead")
    op.drop_index("ix_lead_org_owner_due", table_name="crm_lead")
    op.drop_index("ix_lead_org_created", table_name="crm_lead")
    op.drop_index("ix_lead_org_status_due", table_name="crm_lead")
    op.drop_table("crm_lead")
    # pg_trgm is shared with other schemas in the same database, so it is left in place.
