from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import OperationalError

from testing_agent.services.integration_transaction import local_transaction


@pytest.mark.asyncio
async def test_unknown_driver_error_rolls_back_without_retry():
    session = SimpleNamespace(rollback=AsyncMock())
    error = OperationalError(None, None, Exception())

    @local_transaction
    async def command(service):
        raise error

    with pytest.raises(OperationalError) as raised:
        await command(SimpleNamespace(session=session))
    assert raised.value is error
    session.rollback.assert_awaited_once()
