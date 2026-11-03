from datetime import datetime

from sqlalchemy import delete, func, select, update

from app.models.users import ROLE_SUPERADMIN, AdminUser, AuditLog, AuthSession
from app.repositories.base import SqlRepository


class AdminUserRepository(SqlRepository[AdminUser]):
    model = AdminUser

    def by_email(self, email: str) -> AdminUser | None:
        return self.get_by(email=email.strip().lower())

    def list_all(self) -> list[AdminUser]:
        return list(self.session.scalars(select(AdminUser).order_by(AdminUser.email)))

    def count_all(self) -> int:
        return self.count()

    def count_active_superadmins(self) -> int:
        query = select(func.count()).where(
            AdminUser.role == ROLE_SUPERADMIN, AdminUser.is_active.is_(True)
        )
        return self.session.scalar(query) or 0


class AuthSessionRepository(SqlRepository[AuthSession]):
    model = AuthSession

    def by_token_hash(self, token_hash: str) -> AuthSession | None:
        return self.get_by(token_hash=token_hash)

    def delete_ended(self, before: datetime) -> None:
        """Rows that ended (expired or revoked) before `before`: they only take space."""
        self.session.execute(
            delete(AuthSession).where(
                (AuthSession.expires_at < before) | (AuthSession.revoked_at < before)
            )
        )

    def revoke_all_for_user(self, user_id: int, now: datetime) -> None:
        self.session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )


class AuditLogRepository(SqlRepository[AuditLog]):
    model = AuditLog

    def recent(self, limit: int) -> list[AuditLog]:
        query = select(AuditLog).order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(limit)
        return list(self.session.scalars(query))
