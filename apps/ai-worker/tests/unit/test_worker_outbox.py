import hashlib
import json
import multiprocessing
import os
import stat
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus
from testing_agent_ai_worker.platform.http_client import RequestStartExpired
from testing_agent_ai_worker.worker.outbox import ResultOutbox


def _result(task_id: str = "task-1", *, output: str = "result-yaml") -> TaskResult:
    now = datetime.now(UTC)
    return TaskResult(
        task_id=task_id,
        attempt_id="run-1",
        generate_task_id="generate-1",
        status=TaskStatus.SUCCESS,
        output_yaml=output,
        started_at=now,
        finished_at=now,
    )


def _outbox(
    directory, *, worker_id="worker-a", platform_url="https://platform-a.invalid", **kwargs
):
    return ResultOutbox(
        directory,
        worker_id=worker_id,
        platform_url=platform_url,
        completed_path="/{task_id}/complete",
        **kwargs,
    )


def _drain_while_paused(directory, entered, release):
    def submit(_result, _cutoff):
        entered.set()
        if not release.wait(8):
            raise RuntimeError("test delivery was not released")

    _outbox(directory).drain(submit)


class ResultOutboxTests(unittest.TestCase):
    def test_save_writes_owner_only_entry_and_drain_delivers_it(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            result = _result()
            path = outbox.save(
                result,
                lease_deadline=time.monotonic() + 30,
            )

            self.assertTrue(path.is_file())
            self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(3, payload["version"])
            self.assertEqual("result-yaml", payload["result"]["output_yaml"])

            delivered: list[TaskResult] = []
            outcome = outbox.drain(lambda result, _: delivered.append(result))

            self.assertEqual(1, outcome.delivered)
            self.assertEqual(0, outcome.failed)
            self.assertEqual(0, outcome.expired)
            self.assertEqual([result], delivered)
            self.assertFalse(path.exists())

    def test_expired_entry_is_retained_but_not_delivered(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            path = outbox.save(
                _result(),
                lease_deadline=time.monotonic() - 1,
            )

            delivered: list[TaskResult] = []
            outcome = outbox.drain(lambda result, _: delivered.append(result))

            self.assertEqual(0, outcome.delivered)
            self.assertEqual(1, outcome.expired)
            self.assertEqual([], delivered)
            self.assertTrue(path.with_suffix(".expired").exists())

    def test_each_entry_is_checked_at_the_time_of_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            now = datetime.now(UTC)
            deadline = time.monotonic() + 1
            first = _result("a")
            second = _result("b")
            outbox.save(first, lease_deadline=deadline)
            expired = outbox.save(second, lease_deadline=deadline)

            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.side_effect = [deadline - 1, deadline + 1]
                delivered = []
                outcome = outbox.drain(
                    lambda result, _: delivered.append(result), now=now - timedelta(hours=1)
                )

            self.assertEqual(delivered, [first])
            self.assertEqual(outcome.expired, 1)
            self.assertTrue(expired.with_suffix(".expired").exists())

    def test_explicit_rejection_moves_result_out_of_retry_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            path = outbox.save(_result(), lease_deadline=time.monotonic() + 30)
            request = httpx.Request("POST", "https://platform.invalid/completed")

            def reject(_entry: TaskResult, _cutoff: float) -> None:
                httpx.Response(409, request=request).raise_for_status()

            outcome = outbox.drain(reject)
            self.assertEqual(outcome.rejected, 1)
            self.assertEqual(outcome.failed, 0)
            self.assertFalse(path.exists())
            self.assertTrue(path.with_suffix(".rejected").is_file())
            outbox.drain(lambda _entry, _cutoff: self.fail("a rejected attempt was retried"))

    def test_expiry_during_request_preparation_keeps_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            deadline = time.monotonic() + 60
            path = outbox.save(_result(), lease_deadline=deadline)
            cutoffs = []

            def submit(_result, cutoff):
                cutoffs.append(cutoff)
                raise RequestStartExpired("expired before sending")

            outcome = outbox.drain(submit)
            self.assertEqual(cutoffs, [deadline])
            self.assertEqual((outcome.expired, outcome.failed, outcome.rejected), (1, 0, 0))
            self.assertTrue(path.with_suffix(".expired").is_file())
            self.assertFalse(path.with_suffix(".lock").exists())

    def test_failed_submission_keeps_entry_for_next_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            path = outbox.save(
                _result(),
                lease_deadline=time.monotonic() + 30,
            )

            def fail_submit(_result: TaskResult, _cutoff: float) -> None:
                raise RuntimeError("SECRET-MARKER delivery failed")

            outcome = outbox.drain(fail_submit)

            self.assertEqual(0, outcome.delivered)
            self.assertEqual(1, outcome.failed)
            self.assertTrue(path.exists())

    def test_legacy_unowned_records_are_left_at_the_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            for version in (1, 2):
                legacy = Path(temp_dir) / f"legacy-v{version}.json"
                legacy.write_text(json.dumps({"version": version}))
                before = legacy.read_bytes()
                self.assertEqual(outbox.drain(lambda *_: self.fail("legacy retry")).expired, 0)
                self.assertEqual(legacy.read_bytes(), before)

    def test_shared_volume_isolates_worker_platform_and_clock_domain(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="boot:a"
            ):
                owner = _outbox(temp_dir, retention_seconds=0)
                foreign_worker = _outbox(temp_dir, worker_id="worker-b")
                foreign_platform = _outbox(temp_dir, platform_url="https://platform-b.invalid")
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="boot:b"
            ):
                foreign_clock = _outbox(temp_dir)
            neighbors = (foreign_worker, foreign_platform, foreign_clock)
            original = _result()
            deadline = time.monotonic() + 60
            owned = owner.save(original, lease_deadline=deadline)
            paths = [other.save(original, lease_deadline=deadline) for other in neighbors]
            diagnostics = [
                other.save(_result("rejected"), lease_deadline=deadline, rejected=True)
                for other in neighbors
            ]
            original_bytes = [path.read_bytes() for path in paths + diagnostics]
            submitted = []
            self.assertEqual(
                owner.drain(lambda result, cutoff: submitted.append((result, cutoff))).delivered, 1
            )
            self.assertEqual(submitted, [(original, deadline)])
            self.assertFalse(owned.exists())
            self.assertEqual([path.read_bytes() for path in paths + diagnostics], original_bytes)
            for neighbor in neighbors:
                self.assertEqual(neighbor.drain(lambda *_: None).delivered, 1)

    def test_identity_mismatch_inside_scope_keeps_record_intact(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            path = outbox.save(_result(), lease_deadline=time.monotonic() - 1)
            data = json.loads(path.read_text())
            data["clockIdentity"] = "different-clock"
            path.write_text(json.dumps(data))
            before = path.read_bytes()
            result = outbox.drain(lambda *_: self.fail("foreign entry was sent"))
            self.assertEqual((result.delivered, result.failed, result.expired), (0, 0, 0))
            self.assertEqual(path.read_bytes(), before)

    def test_shared_directory_locks_entry_until_delivery_is_finished(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            path = outbox.save(_result(), lease_deadline=time.monotonic() + 60)
            context = multiprocessing.get_context("spawn")
            entered, release = context.Event(), context.Event()
            peer = context.Process(target=_drain_while_paused, args=(temp_dir, entered, release))
            peer.start()
            try:
                self.assertTrue(entered.wait(7))
                outcome = outbox.drain(
                    lambda _result, _cutoff: self.fail("concurrent duplicate send")
                )
                self.assertEqual(outcome.delivered, 0)
                self.assertEqual(outcome.failed, 0)
                self.assertTrue(path.is_file())
            finally:
                release.set()
                peer.join(timeout=7)
                if peer.is_alive():
                    peer.terminate()
                    peer.join()
            self.assertEqual(peer.exitcode, 0)
            self.assertFalse(path.exists())

    def test_save_with_same_old_stripe_does_not_wait_for_unrelated_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            deadline = time.monotonic() + 60
            first = outbox.save(_result("blocked"), lease_deadline=deadline)

            def old_stripe(name):
                return hashlib.sha256(name.encode()).hexdigest()[0]

            alternatives = (_result(f"other-{index}") for index in range(500))
            other = next(
                item
                for item in alternatives
                if old_stripe(Path(outbox._filename(item)).stem) == old_stripe(first.stem)
            )
            entered, release = threading.Event(), threading.Event()
            drain = threading.Thread(target=_drain_while_paused, args=(temp_dir, entered, release))
            drain.start()
            saved = []
            done = threading.Event()

            def save():
                saved.append(outbox.save(other, lease_deadline=deadline))
                done.set()

            writer = threading.Thread(target=save)
            try:
                self.assertTrue(entered.wait(3))
                writer.start()
                self.assertTrue(done.wait(2), "unrelated save waited for the delivery lock")
                self.assertTrue(saved[0].is_file())
            finally:
                release.set()
                drain.join(5)
                if writer.ident is not None:
                    writer.join(5)
            self.assertFalse(drain.is_alive())
            self.assertFalse(writer.is_alive())

    def test_corrupt_entry_is_discarded(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            outbox.directory.mkdir()
            path = outbox.directory / "corrupt.json"
            path.write_text("{not-json", encoding="utf-8")

            outcome = outbox.drain(lambda _result, _cutoff: None)

            self.assertEqual(1, outcome.discarded)
            self.assertFalse(path.exists())

    def test_retention_prunes_old_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir, retention_seconds=60)
            path = outbox.save(
                _result(),
                lease_deadline=time.monotonic() - 1,
            )
            old = datetime.now(UTC).timestamp() - 3600
            os.utime(path, (old, old))

            outcome = outbox.drain(lambda _result, _cutoff: None)

            self.assertEqual(1, outcome.expired)
            self.assertEqual(1, outcome.discarded)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
