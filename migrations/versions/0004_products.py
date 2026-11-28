"""products, product galleries and contact messages about a product (spec 0003)

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("description_html", sa.Text(), nullable=False),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("stock_status", sa.String(length=30), nullable=False),
        sa.Column("is_featured", sa.Boolean(), nullable=False),
        sa.Column("seo_title", sa.String(length=70), nullable=False),
        sa.Column("seo_description", sa.String(length=160), nullable=False),
        sa.Column("category_id", sa.BigInteger(), nullable=True),
        sa.Column("cover_file_id", sa.BigInteger(), nullable=True),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
            "name !~ '^[[:space:]\\u00a0]*$'", name=op.f("ck_products_name_not_blank")
        ),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_products_slug_format")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published')", name=op.f("ck_products_status_valid")
        ),
        sa.CheckConstraint(
            "status <> 'published' OR published_at IS NOT NULL",
            name=op.f("ck_products_published_has_date"),
        ),
        sa.CheckConstraint(
            "stock_status IN ('in_stock', 'out_of_stock', 'on_request')",
            name=op.f("ck_products_stock_status_valid"),
        ),
        sa.CheckConstraint(
            "price IS NULL OR price >= 0", name=op.f("ck_products_price_not_negative")
        ),
        sa.CheckConstraint(
            "sku IS NULL OR sku !~ '^[[:space:]\\u00a0]*$'",
            name=op.f("ck_products_sku_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_products_category_id_categories"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["cover_file_id"],
            ["stored_files.id"],
            name=op.f("fk_products_cover_file_id_stored_files"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_products")),
        sa.UniqueConstraint("sku", name=op.f("uq_products_sku")),
        sa.UniqueConstraint("slug", name=op.f("uq_products_slug")),
    )
    op.create_index(op.f("ix_products_category_id"), "products", ["category_id"], unique=False)
    op.create_index(op.f("ix_products_is_featured"), "products", ["is_featured"], unique=False)
    op.create_index(
        "ix_products_status_published_at", "products", ["status", "published_at"], unique=False
    )

    op.drop_constraint(
        op.f("ck_file_attachments_owner_type_valid"), "file_attachments", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_file_attachments_owner_type_valid"),
        "file_attachments",
        "owner_type IN ('article', 'product')",
    )

    op.add_column("contact_messages", sa.Column("product_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_contact_messages_product_id_products"),
        "contact_messages",
        "products",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_contact_messages_product_id"), "contact_messages", ["product_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_contact_messages_product_id"), table_name="contact_messages")
    op.drop_constraint(
        op.f("fk_contact_messages_product_id_products"), "contact_messages", type_="foreignkey"
    )
    op.drop_column("contact_messages", "product_id")

    op.execute("DELETE FROM file_attachments WHERE owner_type = 'product'")
    op.drop_constraint(
        op.f("ck_file_attachments_owner_type_valid"), "file_attachments", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_file_attachments_owner_type_valid"),
        "file_attachments",
        "owner_type IN ('article')",
    )

    op.drop_index("ix_products_status_published_at", table_name="products")
    op.drop_index(op.f("ix_products_is_featured"), table_name="products")
    op.drop_index(op.f("ix_products_category_id"), table_name="products")
    op.drop_table("products")
