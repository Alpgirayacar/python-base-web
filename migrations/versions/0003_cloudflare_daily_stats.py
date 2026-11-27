"""cloudflare_daily_stats: Cloudflare Web Analytics daily numbers, kept for good (spec 0002)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cloudflare_daily_stats",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("page_views", sa.BigInteger(), nullable=False),
        sa.Column("visits", sa.BigInteger(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('total', 'pages', 'countries', 'sources', 'devices')",
            name=op.f("ck_cloudflare_daily_stats_kind_valid"),
        ),
        sa.CheckConstraint(
            "page_views >= 0 AND visits >= 0", name=op.f("ck_cloudflare_daily_stats_counts_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cloudflare_daily_stats")),
        sa.UniqueConstraint("day", "kind", "key", name=op.f("uq_cloudflare_daily_stats_row")),
    )
    op.create_index(
        op.f("ix_cloudflare_daily_stats_day"), "cloudflare_daily_stats", ["day"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_cloudflare_daily_stats_day"), table_name="cloudflare_daily_stats")
    op.drop_table("cloudflare_daily_stats")
