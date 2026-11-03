"""Admin users and their server-side sessions (docs/security.md, AuthN / AuthZ).

Users sign in with Google only: no password is ever stored. A sign-in opens an `AuthSession`; the
browser's cookie holds a random token and only its sha256 is stored here, so a database leak does
not leak usable sessions. A session ends at its absolute expiry, after the idle timeout, on
sign-out, and when the user's role changes or the user is deactivated (revoked_at).
"""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    NAME_MAX_LENGTH,
    Entity,
    TimestampMixin,
    one_of,
)

ROLE_SUPERADMIN = "superadmin"
ROLE_ADMIN = "admin"
ROLE_EDITOR = "editor"
# Highest first; a role includes everything the roles after it may do.
ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_EDITOR)

CLIENT_MAX_LENGTH = 30
TOKEN_HASH_LENGTH = 64  # sha256 hex


class AdminUser(TimestampMixin, Entity):
    __tablename__ = "admin_users"
    __table_args__ = (
        CheckConstraint(one_of("role", ROLES), name="role_valid"),
        # Stored lower-case so the unique index is case-insensitive.
        CheckConstraint("email = lower(email)", name="email_lower"),
    )

    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH), unique=True)
    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")
    role: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH), default=ROLE_EDITOR)
    is_active: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSession(Entity):
    __tablename__ = "auth_sessions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admin_users.id", ondelete="CASCADE"), index=True
    )
    # Which kind of client opened it ("web"): shown to the user, never trusted.
    client: Mapped[str] = mapped_column(String(CLIENT_MAX_LENGTH))
    # sha256 (hex) of the cookie's random token; the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(TOKEN_HASH_LENGTH), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Last request seen (written at most once a minute): the idle timeout counts from here.
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Absolute end: created_at + SESSION_HOURS, whatever the activity.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[AdminUser] = relationship(lazy="joined")

    def is_active_at(self, now: datetime) -> bool:
        return self.revoked_at is None and self.expires_at > now


AUDIT_PATH_MAX_LENGTH = 500


class AuditLog(Entity):
    """A row per change an admin user made: who, when, what, the outcome. No body, no IP."""

    __tablename__ = "audit_log"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    role: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(AUDIT_PATH_MAX_LENGTH))
    status: Mapped[int]
