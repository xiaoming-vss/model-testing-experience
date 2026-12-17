from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.db.session import get_session
from testing_agent.repositories.agent import AgentRepository
from testing_agent.services.agent_access import AgentAccess


def get_agent_access(request: Request, session: AsyncSession = Depends(get_session)) -> AgentAccess:
    return AgentAccess(AgentRepository(session), request.app.state.settings)
