"""Panel users (docs/domain.md): who may sign in, with which role.

Rules: there is always at least one active super admin; nobody changes their own role or
deactivates or deletes themselves; a role change or deactivation ends the user's open sessions.
"""

from dataclasses import dataclass

from app.core.clock import Clock
from app.core.errors import ConflictError, NotFoundError, RuleViolationError
from app.models.users import ROLE_SUPERADMIN, ROLES, AdminUser
from app.repositories.unit_of_work import UnitOfWork
from app.service.auth import Caller


@dataclass(frozen=True)
class UserInput:
    email: str
    name: str = ""
    role: str = "editor"


@dataclass(frozen=True)
class UserChange:
    name: str | None = None
    role: str | None = None
    is_active: bool | None = None


class UserService:
    def __init__(self, uow: UnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    def list_all(self) -> list[AdminUser]:
        return self._uow.users.list_all()

    def get(self, user_id: int) -> AdminUser:
        user = self._uow.users.get(user_id)
        if user is None:
            raise NotFoundError("user", user_id)
        return user

    def create(self, data: UserInput) -> AdminUser:
        email = data.email.strip().lower()
        self._check_role(data.role)
        if self._uow.users.by_email(email) is not None:
            raise ConflictError("user_exists", "a user with this address exists")
        user = self._uow.users.add(AdminUser(email=email, name=data.name.strip(), role=data.role))
        self._uow.commit()
        return user

    def update(self, actor: Caller, user_id: int, change: UserChange) -> AdminUser:
        user = self.get(user_id)
        ends_sessions = False
        if change.name is not None:
            user.name = change.name.strip()
        if change.role is not None and change.role != user.role:
            self._check_role(change.role)
            self._not_self(actor, user, "own_role")
            self._keep_a_superadmin(user)
            user.role = change.role
            ends_sessions = True
        if change.is_active is not None and change.is_active != user.is_active:
            if not change.is_active:
                self._not_self(actor, user, "own_account")
                self._keep_a_superadmin(user)
                ends_sessions = True
            user.is_active = change.is_active
        if ends_sessions:
            self._uow.auth_sessions.revoke_all_for_user(user.id, self._clock.now())
        self._uow.commit()
        return user

    def delete(self, actor: Caller, user_id: int) -> None:
        user = self.get(user_id)
        self._not_self(actor, user, "own_account")
        self._keep_a_superadmin(user)
        self._uow.users.delete(user)
        self._uow.commit()

    @staticmethod
    def _check_role(role: str) -> None:
        if role not in ROLES:
            raise RuleViolationError("role_invalid")

    @staticmethod
    def _not_self(actor: Caller, user: AdminUser, what: str) -> None:
        if actor.user_id == user.id:
            raise RuleViolationError(f"cannot_change_{what}")

    def _keep_a_superadmin(self, user: AdminUser) -> None:
        if (
            user.role == ROLE_SUPERADMIN
            and user.is_active
            and self._uow.users.count_active_superadmins() <= 1
        ):
            raise RuleViolationError("last_superadmin")
