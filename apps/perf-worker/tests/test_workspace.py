import os

from testing_agent_perf_worker.runner.workspace import Workspace, cleanup_confirmed


def test_unique_bounded_attempts(tmp_path):
    prefix = "../../" + "长/" + "a" * 150
    roots = {Workspace.create(tmp_path, prefix + suffix).root for suffix in ["1", "1", "2"]}
    assert len(roots) == 3
    assert all(
        root.parent == tmp_path and len(root.name) <= 120 and root.stat().st_mode & 0o777 == 0o700
        for root in roots
    )


def test_cleanup_requires_expired_confirmation_for_exact_result(tmp_path):
    expired, fresh, pending, active, changed = [
        Workspace.create(tmp_path, "same") for _ in range(5)
    ]
    for attempt in expired, fresh, pending, changed:
        attempt.write_result("original")
    for attempt in expired, fresh, changed:
        attempt.confirm("original")
    changed.result_path.write_text("pending")
    for attempt in expired, changed:
        os.utime(attempt.root / ".confirmed", (1, 1))
    for attempt in pending, active:
        os.utime(attempt.root, (1, 1))
    os.utime(pending.result_path, (1, 1))
    cleanup_confirmed(tmp_path)
    assert not expired.root.exists()
    assert fresh.result_path.exists() and active.inputs_dir.exists()
    assert pending.result_path.read_text() == "original"
    assert changed.result_path.read_text() == "pending"
