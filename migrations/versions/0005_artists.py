"""artists and the artist of a product; products lose their price (spec 0004)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "artists",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("bio", sa.Text(), nullable=False),
        sa.Column("avatar_file_id", sa.BigInteger(), nullable=True),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "name !~ '^[[:space:]\\u00a0]*$'", name=op.f("ck_artists_name_not_blank")
        ),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_artists_slug_format")
        ),
        sa.ForeignKeyConstraint(
            ["avatar_file_id"],
            ["stored_files.id"],
            name=op.f("fk_artists_avatar_file_id_stored_files"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artists")),
        sa.UniqueConstraint("slug", name=op.f("uq_artists_slug")),
    )
    op.add_column("products", sa.Column("artist_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_products_artist_id_artists"),
        "products",
        "artists",
        ["artist_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(op.f("ix_products_artist_id"), "products", ["artist_id"], unique=False)
    # No prices anywhere on the site: the column and its rule go.
    op.drop_constraint(op.f("ck_products_price_not_negative"), "products", type_="check")
    op.drop_column("products", "price")


def downgrade() -> None:
    op.add_column("products", sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True))
    op.create_check_constraint(
        op.f("ck_products_price_not_negative"), "products", "price IS NULL OR price >= 0"
    )
    op.drop_index(op.f("ix_products_artist_id"), table_name="products")
    op.drop_constraint(op.f("fk_products_artist_id_artists"), "products", type_="foreignkey")
    op.drop_column("products", "artist_id")
    op.drop_table("artists")
