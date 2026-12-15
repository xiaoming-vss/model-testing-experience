from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

from testing_agent.domain.perf_report import calculate
from testing_agent.schemas.perf_report import Metrics
from testing_agent.services import perf_archive
from testing_agent.services.perf_prometheus import Source, extract


def test_same_name_two_chains_single_sample_and_missing_values():
    source = Source("", "run", "project", {("a", "same"): "s1", ("b", "same"): "s2"}, {})

    def record(scenario, metric, samples):
        return {
            "metric": {
                "__name__": "k6_" + metric,
                "project_id": "project",
                "run_id": "run",
                "scenario": scenario,
                "step": "same",
                "expected_response": "false",
            },
            "values": samples,
        }

    rows = extract(
        source,
        [
            record("a", "http_reqs_total", [[10, "1"]]),
            record("a", "mtx_step_request_duration_p95", [[10, "0.7"], [11, "NaN"]]),
            record("b", "mtx_step_request_duration_p95", [[10, "0.2"]]),
        ],
        9000,
        16000,
    )
    data = calculate(Metrics(run_id="run", start=9000, to=16000), rows, ["s2"], 600)
    assert data.totals == {"requests": 1, "failed": 1}
    assert data.warnings == ["insufficient_samples"]
    assert [(s.step_id, s.points) for s in data.series] == [("s2", [(10000, 200)])]


def test_archive_round_trip_and_range(monkeypatch):
    storage = MagicMock()
    storage.settings = SimpleNamespace(bucket="private")
    storage.client.head_object.side_effect = lambda **kw: {
        "ContentLength": len(storage.client.put_object.call_args.kwargs["Body"]),
        "Metadata": storage.client.put_object.call_args.kwargs["Metadata"],
    }
    sha = perf_archive.put(storage, "key", [{"points": [[10, 2], [15, 3]]}])
    storage.client.get_object.return_value = {
        "Body": BytesIO(storage.client.put_object.call_args.kwargs["Body"])
    }
    monkeypatch.setattr(perf_archive, "ObjectStorage", lambda _: storage)
    manifest = [{"start": 10, "end": 15, "key": "key", "sha256": sha}]
    assert perf_archive.read_archive(storage.settings, manifest, 11, 16) == [{"points": [[15, 3]]}]


def test_execution_uses_worker_precision_at_archive_boundary():
    from datetime import datetime

    from testing_agent.domain.perf_report import execution_bounds
    from testing_agent.models.perf_run import PerfRun

    run = PerfRun(
        started_at=datetime(2026, 12, 14),
        finished_at=datetime(2026, 12, 14, 0, 0, 8),
        result_json={
            "startedAt": "2026-12-14T00:00:00.412Z",
            "finishedAt": "2026-12-14T00:00:08.539Z",
        },
    )
    start, end = execution_bounds(run)
    assert start and start.microsecond == 412000
    assert end and end.microsecond == 539000


def test_sparse_failure_and_counter_reset():
    rows = [
        {
            "metric": "http_reqs_total",
            "id": "ok",
            "step": "s1",
            "expected": True,
            "failed": False,
            "points": [(1000, 5), (2000, 8), (3000, 2)],
        },
        {
            "metric": "http_reqs_total",
            "id": "bad",
            "step": "s1",
            "expected": True,
            "failed": True,
            "points": [(2000, 1)],
        },
    ]
    result = calculate(Metrics(run_id="run", start=1000, to=3000), rows, [], 600)
    by_name = {s.metric: s.points for s in result.series}
    assert by_name["failed"] == [(2000, 1), (3000, 1)]
    assert by_name["qps"] == [(2000, 4), (3000, 3)]
    assert by_name["failureRate"][0] == (2000, 25)


def test_unconfirmed_standard_and_redacted_path():
    from testing_agent.domain.perf_report import describe
    from testing_agent.models.perf_run import PerfRun

    run = PerfRun(
        run_id="r",
        status="completed",
        spec_json={
            "case": {
                "steps": [{"name": "Read", "path": "/orders?customer=private"}],
                "acceptance": {"source": "model_suggested", "criteria": {"http_reqs": ["count>0"]}},
            }
        },
        summary_json={
            "metrics": {
                "http_reqs": {"thresholds": {"count>0": {"ok": True}}, "values": {"count": 3}}
            }
        },
    )
    report = describe(run, None)
    assert report.steps[0].path_template == "/orders"
    assert report.steps[0].values["requests"] is None
    assert report.criteria[0].passed is None
    assert report.criteria[0].actual == 3


def test_preflight_failure_keeps_report_readable_with_malformed_criteria():
    from testing_agent.domain.perf_report import describe
    from testing_agent.models.perf_run import PerfRun

    for criteria in (["count>0"], {"http_reqs": 1}, {"http_reqs": [None]}):
        run = PerfRun(
            run_id="r",
            status="failed",
            spec_json={
                "case": {
                    "steps": [{"name": "Read", "path": "/orders"}],
                    "acceptance": {"source": "model_suggested", "criteria": criteria},
                }
            },
        )
        report = describe(run, None)
        assert report.steps[0].name == "Read"
        assert report.criteria == []
