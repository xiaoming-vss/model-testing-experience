from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.db.session import get_session
from testing_agent.repositories.runtime import RuntimeRepository
from testing_agent.services.runtime import RuntimeService


def runtime_service(session: AsyncSession = Depends(get_session)) -> RuntimeService:
    return RuntimeService(RuntimeRepository(session))
