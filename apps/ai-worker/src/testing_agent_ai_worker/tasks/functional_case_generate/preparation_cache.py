"""Resume only validated preparation work from a failed, frozen platform generation."""

import json
import logging
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from testing_agent_ai_worker.core.errors import AgentOutputError, UserFacingError
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.tasks.retention import RETENTION_HOURS, active_batches

from .batch_checkpoint import BatchCheckpoint

LOGGER = logging.getLogger("testing_agent_ai_worker")


def _eligible(task: Task) -> bool:
    frozen = task.candidate_input or {}
    credentials = task.payload.llm_credentials
    if not (
        task.current_stage == "detailed_cases"
        and task.project_id.strip()
        and task.requirement_id.strip()
        and credentials
        and credentials.model
        and credentials.base_url
        and frozen.get("lineageHash")
        and frozen.get("sources")
        and frozen.get("generationMode") in {"current", "trial"}
    ):
        return False
    try:
        config = json.loads(task.config_json)
    except ValueError:
        return False
    return isinstance(config, dict) and not any(
        config.get(k) for k in ("revisionInstruction", "revisionAttachments", "resultYaml")
    )


@contextmanager
def failed_preparation(task: Task, project: Path, identity: list, journal: BatchCheckpoint):
    """Take one immutable snapshot before running. Never consume another live producer's votes."""
    if not _eligible(task):
        yield
        return
    scope = ["preparation-v1", task.project_id, task.requirement_id, task.candidate_input, identity]
    with ExitStack() as stack:
        try:
            cache = BatchCheckpoint(stack.enter_context(active_batches(project)), scope)
        except (OSError, ValueError) as exc:
            LOGGER.warning("functional_cache_unavailable error_type=%s", type(exc).__name__)
            yield
            return
        # Bind the entry checksum to the scope, even if a file is misplaced.
        key = cache.root.name
        path = cache.root / (key + ".json")
        try:
            if (
                path.is_file()
                and not path.is_symlink()
                and time.time() - path.stat().st_mtime < RETENTION_HOURS * 3600
            ):
                entries = json.loads(cache.read(key) or "{}")
                if isinstance(entries, dict) and all(isinstance(v, str) for v in entries.values()):
                    journal.fallback = entries
        except (OSError, ValueError):
            pass
        journal.prepared = {}
        try:
            yield
        except (AgentOutputError, UserFacingError) as exc:
            if (
                journal.prepared
                and journal.prepared != journal.fallback
                and (not isinstance(exc, AgentOutputError) or exc.transient)
            ):
                try:
                    cache.write(key, json.dumps(journal.prepared, ensure_ascii=False))
                except OSError as error:
                    LOGGER.warning(
                        "functional_cache_write_failed error_type=%s", type(error).__name__
                    )
            raise
        else:
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                LOGGER.warning(
                    "functional_cache_cleanup_failed error_type=%s", type(error).__name__
                )
        finally:
            LOGGER.info(
                "functional_preparation_cache task_id=%s run_id=%s hits=%d batches=%d",
                task.task_id,
                task.attempt_id,
                journal.reused,
                len(journal.prepared),
            )
