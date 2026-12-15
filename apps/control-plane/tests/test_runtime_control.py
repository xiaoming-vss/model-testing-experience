import asyncio
from types import SimpleNamespace

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import update
from support.perf_api import worker_headers, worker_settings
from support.project_api import account, api, project  # noqa: F401

from testing_agent.core import tracing
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.user import User
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.worker_task import WorkerTaskRepository

ROOT = "/v1/admin/runtime"


def test_runtime_admin_and_authenticated_contact(api):  # noqa: F811
    worker_settings(api)
    user, headers = account(api, "operator")
    pid = project(api, headers)
    assert api.get(ROOT, headers=headers).status_code == 403
    assert api.get(ROOT + "/database", headers=headers).status_code == 403
    assert api.put(ROOT + "/nodes", headers=headers, json={}).status_code == 403

    async def promote():
        async with api.app.state.test_sessions() as session:
            await session.execute(
                update(User).where(User.user_id == user["userId"]).values(is_super_admin=True)
            )
            await session.commit()

    asyncio.run(promote())
    assert api.get(ROOT + "/database", headers=headers).json()["data"]["tables"] == []
    path = "/internal/perf-worker/tasks/claim"
    body = {"workerId": "test-1", "capabilities": ["perf-spec-1.1"]}
    assert api.post(path, json=body).status_code == 401
    assert api.get(ROOT, headers=headers).json()["data"]["nodes"] == []
    assert api.post(path, json=body, headers=worker_headers()).status_code == 204
    node = {"workerId": "test-1", "domain": "perf", "draining": True, "labels": ["east"]}
    policy = {"domain": "perf", "projectId": pid, "maxActive": 1, "requiredLabel": "east"}
    assert api.put(ROOT + "/nodes", headers=headers, json=node).status_code == 200
    assert api.put(ROOT + "/policies", headers=headers, json=policy).status_code == 200
    assert api.post(path, json=body, headers=worker_headers()).status_code == 204
    view = api.get(ROOT, headers=headers).json()["data"]
    assert view["nodes"][0]["draining"] and view["nodes"][0]["labels"] == ["east"]
    assert view["policies"] == [policy]
    assert len(view["queues"]) == 5
    assert (
        api.put(ROOT + "/policies", headers=headers, json={**policy, "maxActive": -1}).status_code
        == 400
    )
    assert (
        api.put(
            ROOT + "/policies",
            headers=headers,
            json={**policy, "maxActive": 0, "requiredLabel": ""},
        ).status_code
        == 200
    )
    assert api.get(ROOT, headers=headers).json()["data"]["policies"] == []
    assert api.put(ROOT + "/policies", headers=headers, json=policy).status_code == 200
    assert api.delete(f"/v1/projects/{pid}", headers=headers).status_code == 200

    async def check_removed():
        from testing_agent.models.runtime import ProjectDispatch

        async with api.app.state.test_sessions() as session:
            assert await session.get(ProjectDispatch, (pid, "perf")) is None

    asyncio.run(check_removed())


def test_policy_skips_saturated_projects_and_unmatched_nodes(api):  # noqa: F811
    from testing_agent.models.runtime import ProjectDispatch, WorkerNode

    async def scenario():
        async with api.app.state.test_sessions() as session:
            from testing_agent.models.project import Project

            session.add(Project(project_id="limited", user_id="u", name="test"))
            await session.flush()
            session.add(
                ProjectDispatch(
                    project_id="limited", domain="api", required_label="east", max_active=1
                )
            )
            session.add(
                WorkerNode(
                    domain="api", worker_id="east-1", labels=["east"], last_seen_at=naive_utcnow()
                )
            )
            for key, project_id in [("a", "limited"), ("b", "limited"), ("c", "other")]:
                session.add(
                    WorkerTask(
                        task_id=key,
                        task_type="api_case_debug",
                        run_id=key,
                        domain="api",
                        project_id=project_id,
                    )
                )
            await session.commit()
            repo = WorkerTaskRepository(session)
            assert (await repo.claim_pending("api", worker_id="west")).task_id == "c"
            await session.commit()
            first = await repo.claim_pending("api", worker_id="east-1")
            assert first.task_id == "a"
            first.status = "claimed"
            await session.commit()
            assert (await repo.claim_pending("api", worker_id="east-1")).task_id == "c"

    asyncio.run(scenario())


async def test_trace_links_worker_to_enqueue_without_raw_http_fields(monkeypatch):
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing.trace, "get_tracer", provider.get_tracer)
    saved = []

    async def handler(scope, receive, send):
        if not saved:
            saved.append(tracing.traceparent())
        else:
            tracing.bind_task(SimpleNamespace(traceparent=saved[0], domain="ai", task_id="q1"))
        await send({"type": "http.response.start", "status": 200})

    async def empty(*args):
        return None

    for path in ["/enqueue", "/tasks/{task_id}/completed"]:
        await tracing.TraceMiddleware(handler)(
            {
                "type": "http",
                "route": SimpleNamespace(path=path),
                "headers": [(b"authorization", b"SECRET")],
                "path": "/SECRET",
                "query_string": b"SECRET",
            },
            empty,
            empty,
        )
    spans = exporter.get_finished_spans()
    assert len(spans) == 3
    assert spans[1].parent.span_id == spans[0].context.span_id
    assert spans[1].links[0].context.span_id == spans[2].context.span_id
    assert "SECRET" not in "".join(span.to_json() for span in spans)
    provider.shutdown()


def test_archive_rejects_corrupt_or_unexpected_details():
    import hashlib
    import zlib

    import pytest

    from testing_agent.repositories.run_archive import unpack

    raw = b'{"log_tail":"ok"}'
    detail = SimpleNamespace(
        payload=zlib.compress(raw), original_size=len(raw), sha256=hashlib.sha256(raw).hexdigest()
    )
    assert unpack(detail, {"log_tail": ""}) == {"log_tail": "ok"}
    with pytest.raises(ValueError, match="fields"):
        unpack(detail, {"other": None})
    detail.payload += b"unexpected"
    with pytest.raises(ValueError, match="checksum"):
        unpack(detail, {"log_tail": ""})


def test_database_metrics_are_bounded_and_do_not_include_statements(monkeypatch):
    import pytest
    import sqlalchemy as sa

    from testing_agent.db import health

    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(health, "tracer", provider.get_tracer("test"))
    engine = sa.create_engine("sqlite://")
    health.observe(engine)
    health.observe(engine)
    with engine.connect() as conn:
        conn.execute(sa.text("select :value"), {"value": "private-marker"})
        with pytest.raises(sa.exc.SQLAlchemyError):
            conn.exec_driver_sql("select * from secret_table")
    stats = health.engines[engine]
    assert stats.read()["total"] == 2 and stats.read()["errors"] == 1
    for _ in range(2050):
        stats.record(501, False)
    assert stats.read()["samples"] == 2048
    assert stats.read()["slow"] == 2050 and stats.read()["p99"] == 501
    spans = exporter.get_finished_spans()
    assert len(spans) == 2
    assert all(
        "private-marker" not in s.to_json() and "secret_table" not in s.to_json() for s in spans
    )
    engine.dispose()


async def test_restricted_metrics_do_not_hide_database_health():
    from unittest.mock import AsyncMock, Mock

    import pytest
    from sqlalchemy.exc import OperationalError

    from testing_agent.db.health import health

    session = Mock()
    session.get_bind.return_value.engine.dialect.name = "mysql"
    session.get_bind.return_value.engine.pool = SimpleNamespace()
    session.execute = AsyncMock(
        side_effect=[[("Innodb_row_lock_waits", "2")], [("projects", 12, 1024)]]
    )
    session.scalar = AsyncMock(
        side_effect=OperationalError(None, None, Exception(1227, "restricted"))
    )
    data = await health(session)
    assert data["locks"] == {"innodb_row_lock_waits": 2}
    assert data["tables"] == [{"name": "projects", "rows": 12, "bytes": 1024}]
    session.execute = AsyncMock(return_value=[])
    session.scalar.side_effect = OperationalError(None, None, Exception(2013, "lost connection"))
    with pytest.raises(OperationalError):
        await health(session)


def test_deadlock_reports_only_local_model_names():
    from testing_agent.db.diagnostics import latest_deadlock

    raw = "LATEST DETECTED DEADLOCK\nrecord of table `foreign`.`worker_tasks` secret-value"
    assert latest_deadlock(raw, "local") == {"scope": "other", "tables": []}
    local = (
        raw + "\nrecord of table `local`.`integration_jobs`"
        "\nTRANSACTIONS\nrecord of table `local`.`worker_tasks`"
    )
    assert latest_deadlock(local, "local") == {"scope": "current", "tables": ["integration_jobs"]}
