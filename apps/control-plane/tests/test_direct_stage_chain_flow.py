"""Direct-stage transaction and worker/view regression tests."""

from dataclasses import replace

import pytest
from sqlalchemy import select
from support.ai_execution import AsyncSessionAdapter, seed_task  # noqa: F401
from support.ai_execution import db as db

from testing_agent.models.ai_generation_stage import AiGenerationStage


@pytest.mark.parametrize("enabled", [False, True])
async def test_unconfigured_api_shows_interface_config_without_allocating_rows(
    db,
    monkeypatch,
    enabled,  # noqa: F811
):
    from testing_agent.services import api_interface_config_state
    from testing_agent.services.stage_storage.chain_view import build_chain_view

    settings = api_interface_config_state.get_settings()
    monkeypatch.setattr(
        api_interface_config_state,
        "get_settings",
        lambda: replace(
            settings,
            api_interface_match=replace(
                settings.api_interface_match, unified_config_enabled=enabled
            ),
        ),
    )
    seed_task(db)
    before = len(db.scalars(select(AiGenerationStage)).all())
    view = await build_chain_view(AsyncSessionAdapter(db), "r", "api", None, detail=True)
    assert [stage.stage for stage in view.stages] == [
        "interface_config",
        "interface_extract",
        "api_design",
        "generate",
    ]
    assert not view.configured
    assert len(db.scalars(select(AiGenerationStage)).all()) == before
