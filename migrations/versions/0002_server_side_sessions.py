"""server-side sessions: auth_sessions gets token_hash and last_seen_at; refresh_tokens goes

The web application keeps its admin sessions on the server: the cookie carries a random token and
auth_sessions stores its sha256. The token rotation of the API template (refresh_tokens) is not
used here. Sessions open before this revision cannot be matched to a cookie, so they are removed.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-30 18:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index(op.f("ix_refresh_tokens_session_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.execute("DELETE FROM auth_sessions")
    op.add_column("auth_sessions", sa.Column("token_hash", sa.String(length=64), nullable=False))
    op.add_column(
        "auth_sessions",
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_unique_constraint(
        op.f("uq_auth_sessions_token_hash"), "auth_sessions", ["token_hash"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_auth_sessions_token_hash"), "auth_sessions", type_="unique")
    op.drop_column("auth_sessions", "last_seen_at")
    op.drop_column("auth_sessions", "token_hash")
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["auth_sessions.id"],
            name=op.f("fk_refresh_tokens_session_id_auth_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_tokens_token_hash")),
    )
    op.create_index(
        op.f("ix_refresh_tokens_session_id"), "refresh_tokens", ["session_id"], unique=False
    )
