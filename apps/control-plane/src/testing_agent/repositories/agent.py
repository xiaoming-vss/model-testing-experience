from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import ErrTooManyLoginAttempts
from testing_agent.core.sid import new_id
from testing_agent.core.utc import as_utc
from testing_agent.models.agent import AgentAction, AgentAudit, AgentDevice, AgentGrant
from testing_agent.models.login_rate_limit import LoginRateLimit
from testing_agent.models.project import Project
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.user import User
from testing_agent.repositories.base import BaseRepository


class AgentRepository(BaseRepository):
    async def account(self, uid: str) -> User | None:
        return await self.session.scalar(
            select(User).where(User.user_id == uid).execution_options(populate_existing=True)
        )

    async def device(self, *, request_id=None, code=None, secret=None) -> AgentDevice | None:
        criterion = (
            AgentDevice.request_id == request_id
            if request_id
            else AgentDevice.code_hash == code
            if code
            else AgentDevice.device_hash == secret
        )
        return await self.session.scalar(select(AgentDevice).where(criterion).with_for_update())

    async def transition(self, row: AgentDevice, state: str, now: datetime) -> bool:
        result = await self.session.execute(
            update(AgentDevice)
            .where(
                AgentDevice.id == row.id,
                AgentDevice.state == row.state,
                AgentDevice.expires_at > now,
            )
            .values(state=state)
            .execution_options(synchronize_session=False)
        )
        return isinstance(result, CursorResult) and result.rowcount == 1

    async def grant(self, *, digest=None, grant_id=None) -> AgentGrant | None:
        criterion = AgentGrant.digest == digest if digest else AgentGrant.grant_id == grant_id
        return await self.session.scalar(
            select(AgentGrant)
            .where(criterion)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def actions(self, ids: list[str]) -> list[AgentAction]:
        return list(
            await self.session.scalars(
                select(AgentAction).where(AgentAction.grant_id.in_(ids)).order_by(AgentAction.id)
            )
        )

    async def visible_projects(self, user: User, ids: set[str]) -> list[Project]:
        query = select(Project).where(Project.project_id.in_(ids))
        if not user.is_super_admin:
            member_ids = select(ProjectMember.project_id).where(
                ProjectMember.user_id == user.user_id
            )
            query = query.where(
                or_(Project.user_id == user.user_id, Project.project_id.in_(member_ids))
            )
        return list(await self.session.scalars(query.order_by(Project.id.desc())))

    async def grants(self, uid: str, page: int):
        return list(
            await self.session.scalars(
                select(AgentGrant)
                .where(AgentGrant.user_id == uid)
                .order_by(AgentGrant.id.desc())
                .offset((page - 1) * 20)
                .limit(21)
            )
        )

    async def audit(self, uid: str, page: int, now: datetime):
        return list(
            await self.session.scalars(
                select(AgentAudit)
                .where(AgentAudit.user_id == uid, AgentAudit.created_at >= now - timedelta(days=90))
                .order_by(AgentAudit.id.desc())
                .offset((page - 1) * 20)
                .limit(21)
            )
        )

    def event(self, uid: str, operation: str, grant_id: str | None = None, outcome: int = 0):
        self.add(
            AgentAudit(
                event_id=new_id(),
                user_id=uid,
                grant_id=grant_id,
                operation=operation,
                outcome=outcome,
            )
        )

    async def throttle(self, subject: str, method: str, maximum: int, now: datetime):
        # Serialize counters across API replicas. A simultaneous first insert fails closed.
        row = await self.session.scalar(
            select(LoginRateLimit)
            .where(
                LoginRateLimit.auth_method == method,
                LoginRateLimit.username == subject,
                LoginRateLimit.client_ip == "agent",
            )
            .with_for_update()
        )
        if not row:
            row = LoginRateLimit(
                auth_method=method,
                username=subject,
                client_ip="agent",
                window_started_at=now,
                attempt_count=0,
            )
            self.add(row)
        if now >= as_utc(row.window_started_at) + timedelta(minutes=1):
            row.attempt_count = 0
            row.window_started_at = now
        if row.attempt_count >= maximum:
            raise ErrTooManyLoginAttempts()
        row.attempt_count += 1
        try:
            await self.commit()
        except IntegrityError as exc:
            await self.rollback()
            raise ErrTooManyLoginAttempts() from exc

    async def cleanup(self, now: datetime):
        await self.session.execute(delete(AgentDevice).where(AgentDevice.expires_at <= now))
        await self.session.execute(
            delete(AgentAudit).where(AgentAudit.created_at < now - timedelta(days=90))
        )
        await self.session.execute(
            delete(LoginRateLimit).where(
                LoginRateLimit.auth_method.in_(["agent_device", "agent_inspect"]),
                LoginRateLimit.window_started_at < now - timedelta(days=1),
            )
        )
