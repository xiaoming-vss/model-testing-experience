import fcntl
import hashlib
import json
import multiprocessing
import os
import stat
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus
from testing_agent_ai_worker.platform.http_client import RequestStartExpired
from testing_agent_ai_worker.worker.outbox import PENDING_LEASE_GRACE_SECONDS, ResultOutbox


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
    def test_cleanup_error_cannot_retry_a_delivered_result(self):
        with tempfile.TemporaryDirectory() as temp:
            workspaces = Path(temp).resolve() / "workspaces"
            outbox = _outbox(temp, workspaces=workspaces)
            result = _result()
            task_key = hashlib.sha256(result.task_id.encode()).hexdigest()[:24]
            result._completed_batch = (
                workspaces
                / ("project-" + "a" * 24)
                / f"task-{task_key}"
                / "functional-batches"
                / ("b" * 64)
            )
            path = outbox.save(result, lease_deadline=time.monotonic() + 30)
            with (
                patch(
                    "testing_agent_ai_worker.tasks.retention.remove_batches",
                    side_effect=OSError("SECRET-MARKER"),
                ) as cleanup,
                self.assertLogs("testing_agent_ai_worker.tasks.retention", level="WARNING") as logs,
            ):
                outcome = outbox.drain(lambda result, deadline: None)
            cleanup.assert_called_once()
            self.assertNotIn("SECRET-MARKER", str(logs.output))
            self.assertEqual(outcome.delivered, 1)
            self.assertEqual(outcome.failed, 0)
            self.assertFalse(path.exists())

    def test_recovery_waits_for_each_saved_record_to_be_attempted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            outbox = _outbox(temp_dir)
            result = _result("a-locked")
            deadline = time.monotonic() + 10
            written, release = threading.Event(), threading.Event()
            lock = outbox._entry_lock
            delivered = []

            @contextmanager
            def pause_writer(path, *, blocking=False, create=False):
                with lock(path, blocking=blocking, create=create) as acquired:
                    yield acquired
                    if blocking and path.name == outbox._filename(result):
                        written.set()
                        self.assertTrue(release.wait(3), "test writer did not release")

            outbox.save(_result("z-healthy"), lease_deadline=deadline)
            with patch.object(outbox, "_entry_lock", pause_writer), ThreadPoolExecutor() as pool:
                writer = pool.submit(outbox.save, result, lease_deadline=deadline)
                try:
                    self.assertTrue(written.wait(2))
                    partial = outbox.drain(lambda event, _: delivered.append(event.task_id))
                    self.assertEqual(partial.delivered, 1)
                    self.assertEqual(delivered, ["z-healthy"])
                    self.assertFalse(outbox.wait_for_recovery(0.02))
                finally:
                    release.set()
                path = writer.result(2)

            def submit(event, cutoff):
                self.assertEqual(event, result)
                self.assertEqual(cutoff, deadline)
                raise httpx.ConnectError("fixture")

            self.assertEqual(outbox.drain(submit).failed, 1)
            self.assertTrue(outbox.wait_for_recovery(0))
            self.assertTrue(path.is_file())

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

            with (
                patch("testing_agent_ai_worker.worker.outbox.time") as clock,
                patch("testing_agent_ai_worker.worker.outbox.datetime") as wall,
            ):
                clock.monotonic.side_effect = [deadline - 1, deadline + 1]
                wall.now.return_value = now - timedelta(hours=1)
                delivered = []
                outcome = outbox.drain(lambda result, _: delivered.append(result))
                wall.now.assert_not_called()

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

    def test_deeply_nested_record_cannot_block_later_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            outbox = _outbox(directory)
            deadline = time.monotonic() + 30
            path = outbox.save(_result("a"), lease_deadline=deadline)
            path.write_text("[" * 10000 + "]" * 10000)
            outbox.save(_result("b"), lease_deadline=deadline)
            delivered = []
            outcome = outbox.drain(lambda result, _: delivered.append(result.task_id))
            self.assertEqual(outcome.discarded, 1)
            self.assertEqual(delivered, ["b"])
            self.assertTrue(outbox.wait_for_recovery(0))

    def test_replaced_record_retires_local_wait_without_sending_foreign_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            outbox = _outbox(directory)
            path = outbox.save(_result(), lease_deadline=time.monotonic() + 30)
            payload = json.loads(path.read_text())
            payload["clockIdentity"] = "another-boot"
            path.write_text(json.dumps(payload))
            outbox.drain(lambda *_: self.fail("unexpected delivery"))
            self.assertTrue(path.exists())
            self.assertTrue(outbox.wait_for_recovery(0))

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
            self.assertEqual(0, outcome.discarded)
            self.assertTrue(path.with_suffix(".expired").is_file())
            outbox.sweep()
            self.assertFalse(path.with_suffix(".expired").exists())

    def test_sweep_reclaims_migrated_records_scopes_and_orphan_locks_after_seven_days(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            sweeper = _outbox(root)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="old-boot:ns"
            ):
                retired = _outbox(root, worker_id="retired")
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="live-boot:ns"
            ):
                external = _outbox(root, worker_id="external")
            now = datetime.now(UTC)
            old = (now - timedelta(days=8)).timestamp()

            def legacy(version, age):
                path = root / sweeper._filename(_result(f"legacy-{version}-{age}"))
                path.write_text(
                    json.dumps(
                        {
                            "version": version,
                            "leaseExpiresAt": (now - timedelta(days=age)).isoformat(),
                            "result": _result().model_dump(mode="json"),
                        }
                    )
                )
                stamp = (now - timedelta(days=age)).timestamp()
                os.utime(path, (stamp, stamp))
                return path

            old_legacy = [legacy(version, 8) for version in (1, 2)]
            recent_legacy = [legacy(version, 6) for version in (1, 2)]
            legacy_temporary = root / ".result-abcdef12.tmp"
            legacy_temporary.write_text("old")
            os.utime(legacy_temporary, (old, old))
            stale = retired.save(_result("stale-pending"), lease_deadline=time.monotonic() - 10)
            stale_rejected = retired.save(
                _result("stale-rejected"), lease_deadline=time.monotonic() - 10, rejected=True
            )
            orphan = retired.directory / sweeper._filename(_result("orphan"))
            orphan = orphan.with_suffix(".lock")
            orphan.touch()
            for path in (stale, stale_rejected, orphan):
                os.utime(path, (old, old))
            recent_external = external.save(_result("recent"), lease_deadline=time.monotonic() + 30)
            live = sweeper.save(_result("live"), lease_deadline=time.monotonic() + 60)
            live_payload = json.loads(live.read_text())
            live_payload["leaseExpiresAt"] = (now - timedelta(days=8)).isoformat()
            live.write_text(json.dumps(live_payload))
            os.utime(live, (old, old))

            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                observed_at = time.monotonic()
                clock.monotonic.return_value = observed_at
                sweeper.sweep(now=now)

                self.assertTrue(all(path.is_file() for path in old_legacy))
                self.assertTrue(legacy_temporary.is_file())
                self.assertTrue(stale.is_file())
                self.assertFalse(stale_rejected.exists())
                self.assertFalse(orphan.exists())
                self.assertTrue(all(path.is_file() for path in recent_legacy))
                self.assertTrue(recent_external.is_file())
                self.assertTrue(live.is_file())

                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=now)
                self.assertTrue(all(not path.exists() for path in old_legacy))
                self.assertFalse(legacy_temporary.exists())
                self.assertTrue(all(path.is_file() for path in recent_legacy))
                self.assertFalse(retired.directory.exists())

    def test_wall_clock_ahead_preserves_first_v1_publish_paused_after_fsync(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sweeper = _outbox(root)
            result = _result()
            target = root / sweeper._filename(result)
            now = datetime.now(UTC)
            payload = {
                "version": 1,
                "leaseExpiresAt": (now + timedelta(seconds=30)).isoformat(),
                "result": result.model_dump(mode="json"),
            }
            ready, release = threading.Event(), threading.Event()

            def publish():
                # Historical v1 saving wrote an anonymous file and renamed it without a lock.
                fd, name = tempfile.mkstemp(dir=root, prefix=".result-", suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                ready.set()
                if not release.wait(5):
                    raise TimeoutError("v1 publish was not released")
                os.replace(name, target)

            with ThreadPoolExecutor(max_workers=1) as executor:
                saved = executor.submit(publish)
                try:
                    self.assertTrue(ready.wait(5))
                    self.assertFalse(target.exists())
                    sweeper.sweep(now=now + timedelta(days=8))
                finally:
                    release.set()
                saved.result(timeout=5)

            self.assertEqual(json.loads(target.read_text()), payload)
            self.assertEqual(list(root.glob(".result-*.tmp")), [])

    def test_old_v1_temporary_files_need_grace_for_each_file_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sweeper = _outbox(root)
            now = datetime.now(UTC)
            old = (now - timedelta(days=8)).timestamp()
            stale, replaced, recent = (root / f".result-{name}.tmp" for name in ("a", "b", "c"))
            for path in (stale, replaced, recent):
                path.write_text("incomplete")
            for path in (stale, replaced):
                os.utime(path, (old, old))

            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10
                sweeper.sweep(now=now)
                clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS - 0.001
                sweeper.sweep(now=now)
                self.assertTrue(stale.is_file())
                self.assertTrue(replaced.is_file())

                replacement = root / "replacement"
                replacement.write_text("new contents")
                os.utime(replacement, (old, old))
                replacement.replace(replaced)
                clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=now)
                self.assertFalse(stale.exists())
                self.assertEqual(replaced.read_text(), "new contents")

                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=now)
                self.assertFalse(replaced.exists())
                self.assertTrue(recent.is_file())

    def test_wall_clock_ahead_waits_for_grace_before_reclaiming_unlocked_legacy_results(self):
        for version in (1, 2):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sweeper = _outbox(root)
                result = _result(f"legacy-{version}")
                path = root / sweeper._filename(result)
                original_wall = datetime.now(UTC)
                wall_ahead = original_wall + timedelta(days=8)
                payload = {
                    "version": version,
                    "leaseExpiresAt": (original_wall + timedelta(seconds=30)).isoformat(),
                    "result": result.model_dump(mode="json"),
                }
                if version == 2:
                    payload["clockIdentity"] = "other-boot:ns"
                    payload["leaseDeadlineMonotonic"] = 10030
                    stripe = hashlib.sha256(path.stem.encode()).hexdigest()[0]
                    with (root / f".lock-{stripe}").open("wb") as held:
                        fcntl.flock(held, fcntl.LOCK_EX)
                        path.write_text(json.dumps(payload))
                else:
                    path.write_text(json.dumps(payload))
                before = path.read_bytes()

                with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                    clock.monotonic.return_value = 10
                    sweeper.sweep(now=wall_ahead)
                    self.assertEqual(path.read_bytes(), before)

                    clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS - 0.001
                    sweeper.sweep(now=wall_ahead + timedelta(days=30))
                    self.assertEqual(path.read_bytes(), before)

                    clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS
                    sweeper.sweep(now=wall_ahead)
                    self.assertFalse(path.exists())

    def test_sweep_rechecks_v1_file_replaced_while_reading_for_reclaim(self):
        with tempfile.TemporaryDirectory() as tmp:
            sweeper = _outbox(tmp)
            path = Path(tmp) / sweeper._filename(_result())
            now = datetime.now(UTC)
            wall_ahead = now + timedelta(days=8)
            path.write_text(json.dumps({"version": 1, "leaseExpiresAt": now.isoformat()}))
            replacement = json.dumps(
                {"version": 1, "leaseExpiresAt": (now + timedelta(seconds=30)).isoformat()}
            )
            read_text = Path.read_text

            def read_then_replace(candidate, **kwargs):
                contents = read_text(candidate, **kwargs)
                self.assertEqual(candidate, path)
                temporary = path.with_name(".result-abcdef12.tmp")
                temporary.write_text(replacement)
                temporary.replace(path)
                return contents

            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10
                sweeper.sweep(now=wall_ahead)
                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                with patch.object(Path, "read_text", read_then_replace):
                    sweeper.sweep(now=wall_ahead)

            self.assertEqual(path.read_text(), replacement)

    def test_wall_clock_ahead_cannot_delete_an_unlocked_foreign_pending_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = _outbox(tmp)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="different"
            ):
                sweeper = _outbox(tmp)
            result = _result()
            path = owner.save(result, lease_deadline=time.monotonic() + 30)
            before = path.read_bytes()
            wall_ahead = datetime.now(UTC) + timedelta(days=8)

            sweeper.sweep(now=wall_ahead)

            self.assertEqual(path.read_bytes(), before)
            received = []
            self.assertEqual(owner.drain(lambda item, _: received.append(item)).delivered, 1)
            self.assertEqual(received, [result])

    def test_foreign_pending_is_reclaimable_only_after_local_monotonic_grace(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = _outbox(tmp)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="different"
            ):
                sweeper = _outbox(tmp)
            path = owner.save(_result(), lease_deadline=time.monotonic() - 1)
            wall_ahead = datetime.now(UTC) + timedelta(days=8)
            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10
                sweeper.sweep(now=wall_ahead)
                self.assertTrue(path.exists())
                clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS - 0.001
                sweeper.sweep(now=wall_ahead + timedelta(days=30))
                self.assertTrue(path.exists())
                clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=wall_ahead)
                self.assertFalse(path.exists())
                self.assertFalse(path.parent.exists())

    def test_foreign_file_replacement_restarts_grace(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = _outbox(tmp)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="different"
            ):
                sweeper = _outbox(tmp)
            path = owner.save(_result(output="old"), lease_deadline=time.monotonic() - 1)
            wall_ahead = datetime.now(UTC) + timedelta(days=8)
            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10
                sweeper.sweep(now=wall_ahead)
            replacement = _result(output="new")
            owner.save(replacement, lease_deadline=time.monotonic() + 30)
            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10 + PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=wall_ahead)
                self.assertTrue(path.exists())
            received = []
            self.assertEqual(owner.drain(lambda result, _: received.append(result)).delivered, 1)
            self.assertEqual(received, [replacement])

    def test_foreign_observation_capacity_defers_excess_and_then_reclaims_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = _outbox(tmp)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="different"
            ):
                sweeper = _outbox(tmp)
            paths = [
                owner.save(_result(name), lease_deadline=time.monotonic() - 1)
                for name in ("first", "second")
            ]
            wall_ahead = datetime.now(UTC) + timedelta(days=8)
            with (
                patch("testing_agent_ai_worker.worker.outbox.time") as clock,
                patch("testing_agent_ai_worker.worker.outbox.MAX_PENDING_OBSERVATIONS", 1),
            ):
                clock.monotonic.return_value = 10
                sweeper.sweep(now=wall_ahead)
                self.assertEqual(len(sweeper._pending_observations), 1)
                self.assertTrue(all(path.exists() for path in paths))
                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=wall_ahead)
                self.assertEqual(sum(path.exists() for path in paths), 1)
                sweeper.sweep(now=wall_ahead)
                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                sweeper.sweep(now=wall_ahead)
                self.assertFalse(any(path.exists() for path in paths))
                self.assertEqual(sweeper._pending_observations, {})

    def test_sweep_skips_stale_file_in_an_active_delivery_in_another_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = _outbox(tmp)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="different"
            ):
                cleaner = _outbox(tmp)
            path = owner.save(_result(), lease_deadline=time.monotonic() + 60)
            now = datetime.now(UTC)
            old = now - timedelta(days=8)
            payload = json.loads(path.read_text())
            payload["leaseExpiresAt"] = old.isoformat()
            path.write_text(json.dumps(payload))
            os.utime(path, (old.timestamp(), old.timestamp()))
            context = multiprocessing.get_context("spawn")
            entered, release = context.Event(), context.Event()
            peer = context.Process(target=_drain_while_paused, args=(tmp, entered, release))
            peer.start()
            try:
                self.assertTrue(entered.wait(7))
                cleaner.sweep(now=now)
                self.assertTrue(path.is_file())
            finally:
                release.set()
                peer.join(timeout=7)
                if peer.is_alive():
                    peer.terminate()
                    peer.join()
            self.assertEqual(peer.exitcode, 0)
            self.assertFalse(path.exists())

    def test_sweep_respects_v2_stripe_during_rolling_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outbox = _outbox(root)
            path = root / outbox._filename(_result("legacy-v2"))
            now = datetime.now(UTC)
            old = now - timedelta(days=8)
            path.write_text(json.dumps({"version": 2, "leaseExpiresAt": old.isoformat()}))
            os.utime(path, (old.timestamp(), old.timestamp()))
            stripe = hashlib.sha256(path.stem.encode()).hexdigest()[0]
            anchor = root / f".lock-{stripe}"
            with patch("testing_agent_ai_worker.worker.outbox.time") as clock:
                clock.monotonic.return_value = 10
                outbox.sweep(now=now)
                with anchor.open("wb") as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    inode = os.fstat(held.fileno()).st_ino
                    clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                    outbox.sweep(now=now)
                    self.assertTrue(path.is_file())
                outbox.sweep(now=now)
                self.assertTrue(path.is_file())
                clock.monotonic.return_value += PENDING_LEASE_GRACE_SECONDS
                outbox.sweep(now=now)
            self.assertFalse(path.exists())
            self.assertEqual(anchor.stat().st_ino, inode)

    def test_sweep_skips_stale_temporary_file_during_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            outbox = _outbox(tmp)
            saved = []
            temp_files = []
            replacing, release = threading.Event(), threading.Event()
            replace = os.replace
            old = (datetime.now(UTC) - timedelta(days=8)).timestamp()

            def pause_replace(source, target):
                temp_files.append(Path(source))
                os.utime(source, (old, old))
                replacing.set()
                release.wait(5)
                return replace(source, target)

            def save():
                saved.append(outbox.save(_result(), lease_deadline=time.monotonic() + 60))

            with patch(
                "testing_agent_ai_worker.worker.outbox.os.replace", side_effect=pause_replace
            ):
                writer = threading.Thread(target=save)
                writer.start()
                try:
                    self.assertTrue(replacing.wait(3))
                    outbox.sweep()
                    self.assertTrue(temp_files[0].is_file())
                finally:
                    release.set()
                    writer.join(5)
            self.assertFalse(writer.is_alive())
            self.assertEqual(len(saved), 1)
            self.assertTrue(saved[0].is_file())


if __name__ == "__main__":
    unittest.main()
