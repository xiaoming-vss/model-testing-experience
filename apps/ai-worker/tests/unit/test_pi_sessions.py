import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from testing_agent_ai_worker.agent.pi_sessions import active_session
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.tasks.git_workspace import sweep_task_artifacts


class SessionRetentionTests(unittest.TestCase):
    def test_sweep_protects_running_and_freshly_resumed_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = PiConfig(runtime_root=tmp)
            sessions = Path(tmp).resolve() / "sessions"
            sessions.mkdir()
            stale, active, recent = [sessions / (c * 64 + ".jsonl") for c in "abc"]
            for path in (stale, active, recent):
                path.touch()
            old = sessions / ("d" * 64)
            old.mkdir()
            for path in (stale, active, old):
                os.utime(path, (1, 1))
            with patch("testing_agent_ai_worker.tasks.git_workspace.datetime") as clock:
                clock.now.return_value = datetime.now(UTC)
                with active_session(active):
                    sweep_task_artifacts(config)
                    self.assertFalse(stale.exists())
                    self.assertFalse(old.exists())
                    self.assertTrue(active.exists())
                    self.assertTrue(recent.exists())
                sweep_task_artifacts(config)
                self.assertTrue(active.exists())
