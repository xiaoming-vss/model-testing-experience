from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from test_worker.control_plane.artifacts import ArtifactUploader


def test_artifacts_use_private_signed_upload_and_stable_references(tmp_path):
    path = tmp_path / "shot.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n")
    calls = []

    def request(method, endpoint, body):
        calls.append((endpoint, body))
        if endpoint.endswith("/uploads"):
            return {
                "fileId": "f",
                "upload": {
                    "url": "https://s3.test/upload",
                    "fields": {"policy": "signed"},
                },
            }
        return {"fileId": "f", "path": "/v1/files/f/download"}

    def s3(request):
        assert "X-Worker-Token" not in request.headers
        assert "Authorization" not in request.headers
        assert b"PNG" in request.read()
        return httpx.Response(204)

    original = httpx.Client
    with patch(
        "test_worker.control_plane.artifacts.httpx.Client",
        side_effect=lambda **kw: original(transport=httpx.MockTransport(s3), **kw),
    ):
        uploader = ArtifactUploader(
            SimpleNamespace(artifacts_root_dir=str(tmp_path), worker_id="w"), request
        )
        result = uploader.publish("t", {"stepResults": [{"screenshotPath": str(path)}]})
        assert result["stepResults"][0]["screenshotPath"] == "/v1/files/f/download"
        assert (
            uploader.publish("t", {"tracePath": str(path)})["tracePath"]
            == "/v1/files/f/download"
        )
        assert len(calls) == 2
        assert path.exists()
        uploader.cleanup("t")
        assert not path.exists()


def test_failed_artifact_upload_preserves_original_and_does_not_complete(tmp_path):
    path = tmp_path / "trace.zip"
    path.write_bytes(b"zip")
    calls = []

    def request(method, endpoint, body):
        calls.append(endpoint)
        return {
            "fileId": "f",
            "upload": {"url": "https://s3.test/upload", "fields": {}},
        }

    original = httpx.Client
    with patch(
        "test_worker.control_plane.artifacts.httpx.Client",
        side_effect=lambda **kw: original(
            transport=httpx.MockTransport(lambda _: httpx.Response(403)), **kw
        ),
    ):
        uploader = ArtifactUploader(
            SimpleNamespace(artifacts_root_dir=str(tmp_path), worker_id="w"), request
        )
        with pytest.raises(ValueError, match="S3"):
            uploader.publish("t", {"tracePath": str(path)})
        uploader.cleanup("t")
        assert path.exists()
        assert len(calls) == 1
        with pytest.raises(ValueError, match="outside"):
            uploader.upload("t", str(tmp_path.parent / "outside"))


def test_accepted_report_cleanup_preserves_replacements_and_continues_after_os_error(
    tmp_path, monkeypatch, capsys
):
    import hashlib
    from pathlib import Path

    uploader = ArtifactUploader(SimpleNamespace(artifacts_root_dir=str(tmp_path)), None)
    digest = hashlib.sha256(b"uploaded").hexdigest()
    locked, changed, ordinary = [
        tmp_path / name for name in ("locked", "changed", "ordinary")
    ]
    for path in (locked, changed, ordinary):
        path.write_bytes(b"uploaded")
        uploader.uploaded["t", str(path), digest] = "/files/f"
    changed.write_bytes(b"replacement")
    unlink = Path.unlink

    def remove(path, **kwargs):
        if path == locked:
            raise PermissionError("SECRET")
        unlink(path, **kwargs)

    monkeypatch.setattr(Path, "unlink", remove)
    uploader.cleanup("t")
    assert locked.exists() and changed.read_bytes() == b"replacement"
    assert not ordinary.exists() and not uploader.uploaded
    log = capsys.readouterr().out
    assert "PermissionError" in log and "SECRET" not in log


@pytest.mark.parametrize("loss", ["ticket", "storage", "confirmation"])
def test_lease_loss_cannot_publish_or_cache_late_artifacts(tmp_path, loss):
    from test_worker.core.reporting import (
        ExecutionLeaseLost,
        ReportAttempt,
        current_attempt,
    )
    from test_worker.poller.task_poller import TaskLease

    lease = TaskLease(30)
    headers = {"X-Worker-Id": "w", "X-Run-Id": "r", "X-Worker-Lease-Proof": "proof"}
    attempt = ReportAttempt("t", lease.is_expired, headers)
    path = tmp_path / "shot.png"
    path.write_bytes(b"image")
    calls = []

    def stage(name):
        calls.append(name)
        if name == loss:
            lease.expire()

    def request(method, endpoint, body, **options):
        assert options["headers"] == headers
        if endpoint.endswith("/uploads"):
            stage("ticket")
            return {
                "fileId": "f",
                "upload": {"url": "https://s3.test/upload", "fields": {}},
            }
        stage("confirmation")
        return {"path": "/v1/files/f/download"}

    def storage(request):
        assert "X-Worker-Lease-Proof" not in request.headers
        stage("storage")
        return httpx.Response(204)

    uploader = ArtifactUploader(
        SimpleNamespace(worker_id="w", artifacts_root_dir=str(tmp_path)), request
    )
    original = httpx.Client
    token = current_attempt.set(attempt)
    try:
        with patch(
            "test_worker.control_plane.artifacts.httpx.Client",
            side_effect=lambda **kw: original(
                transport=httpx.MockTransport(storage), **kw
            ),
        ):
            for _ in range(2):
                with pytest.raises(ExecutionLeaseLost):
                    uploader.upload("t", path)
        stages = ["ticket", "storage", "confirmation"]
        assert calls == stages[: stages.index(loss) + 1]
        assert not attempt.uploaded and path.exists()
    finally:
        current_attempt.reset(token)


def test_reused_task_has_isolated_bounded_uploads(tmp_path, monkeypatch):
    from test_worker.core.reporting import (
        ExecutionLeaseLost,
        ReportAttempt,
        current_attempt,
    )

    monkeypatch.setattr("test_worker.control_plane.artifacts.MAX_UPLOAD_CACHE", 2)
    paths = [tmp_path / f"{i}.png" for i in range(3)]
    for path in paths:
        path.write_bytes(b"image")

    def request(method, endpoint, body, headers):
        if endpoint.endswith("/uploads"):
            return {
                "fileId": "f",
                "upload": {"url": "https://s3.test/upload", "fields": {}},
            }
        return {"path": headers["X-Run-Id"]}

    uploader = ArtifactUploader(
        SimpleNamespace(worker_id="w", artifacts_root_dir=str(tmp_path)), request
    )
    with patch("test_worker.control_plane.artifacts.httpx.Client") as storage:
        storage.return_value.__enter__.return_value.post.return_value = httpx.Response(
            204
        )
        for run in ("first", "second"):
            attempt = ReportAttempt("t", lambda: False, {"X-Run-Id": run})
            token = current_attempt.set(attempt)
            try:
                for path in paths:
                    assert uploader.upload("t", path) == run
                assert len(attempt.uploaded) == 2
                assert all(key[1] != str(paths[0]) for key in attempt.uploaded)
                attempt.close()
                assert not attempt.uploaded
                with pytest.raises(ExecutionLeaseLost):
                    uploader.upload("t", paths[0])
            finally:
                current_attempt.reset(token)


@pytest.mark.parametrize("expired", [True, False])
def test_revocation_releases_poller_before_stalled_storage_returns(tmp_path, expired):
    import asyncio
    from threading import Event

    from test_worker.core.reporting import (
        ExecutionLeaseLost,
        ReportAttempt,
        current_attempt,
    )
    from test_worker.core.reporting import report_in_thread
    from test_worker.poller.task_poller import TaskLease, TaskPoller

    path = tmp_path / "shot.png"
    path.write_bytes(b"image")
    entered, release, done = Event(), Event(), Event()
    calls = []

    def request(method, endpoint, body):
        calls.append(endpoint)
        return {
            "fileId": "f",
            "upload": {"url": "https://s3.test/upload", "fields": {}},
        }

    def storage(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return httpx.Response(204)

    config = SimpleNamespace(worker_id="w", artifacts_root_dir=str(tmp_path))
    uploader = ArtifactUploader(config, request)

    def report(task_id, result):
        try:
            uploader.upload(task_id, path)
        finally:
            done.set()

    async def run():
        poller = TaskPoller(
            config, SimpleNamespace(report_task_completed=report), None, None
        )
        lease = TaskLease(30)
        attempt = ReportAttempt("t", lease.is_expired, None)
        token = current_attempt.set(attempt)
        try:
            delivery = asyncio.create_task(
                poller._report_completion("ui", "t", {}, lease)
            )
            assert await asyncio.to_thread(entered.wait, 5)
            expected = ["/internal/ui-worker/tasks/t/files/uploads"]
            if expired:
                lease.expire()
                with pytest.raises(ExecutionLeaseLost):
                    await asyncio.wait_for(delivery, 1)
            else:
                delivery.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await delivery
                await report_in_thread("t", calls.append, "stopped")
                expected.append("stopped")
            assert not done.is_set()
            release.set()
            assert await asyncio.to_thread(done.wait, 5)
            assert calls == expected
            assert not attempt.uploaded
        finally:
            release.set()
            current_attempt.reset(token)

    with patch("test_worker.control_plane.artifacts.httpx.Client") as client:
        client.return_value.__enter__.return_value.post.side_effect = storage
        asyncio.run(run())
