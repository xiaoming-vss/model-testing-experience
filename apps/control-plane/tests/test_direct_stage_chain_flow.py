"""Direct-stage transaction and worker/view regression tests."""

from dataclasses import replace

from sqlalchemy import select
from support.ai_execution import AsyncSessionAdapter, seed_task  # noqa: F401
from support.ai_execution import db as db

from testing_agent.models.ai_generation_stage import AiGenerationStage


def pin_unified_config(monkeypatch, enabled: bool) -> None:
    """Pin the api unified-config switch so the expected stages do not follow local config."""
    from testing_agent.services.stage_storage import chain_view

    settings = chain_view.get_settings()
    monkeypatch.setattr(
        chain_view,
        "get_settings",
        lambda: replace(
            settings,
            api_interface_match=replace(
                settings.api_interface_match, unified_config_enabled=enabled
            ),
        ),
    )


async def test_unconfigured_chain_view_does_not_create_stages(db, monkeypatch):  # noqa: F811
    from testing_agent.services.stage_storage.chain_view import build_chain_view

    pin_unified_config(monkeypatch, enabled=False)
    seed_task(db)
    before = len(db.scalars(select(AiGenerationStage)).all())
    view = await build_chain_view(AsyncSessionAdapter(db), "r", "api", None, detail=True)
    assert [stage.stage for stage in view.stages] == [
        "interface_extract",
        "api_design",
        "generate",
    ]
    assert not view.configured
    assert len(db.scalars(select(AiGenerationStage)).all()) == before


async def test_unconfigured_chain_view_lists_interface_config_when_unified(db, monkeypatch):  # noqa: F811
    from testing_agent.services.stage_storage.chain_view import build_chain_view

    pin_unified_config(monkeypatch, enabled=True)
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
