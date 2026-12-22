"""Publish execution artifacts to S3 before reporting stable references."""

import hashlib
from pathlib import Path

import httpx

from ..core import logger
from ..core.reporting import current_attempt

MAX_UPLOAD_CACHE = 512


def _digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


class ArtifactUploader:
    def __init__(self, config, request):
        self.config, self.request = config, request
        self.uploaded: dict[tuple[str, str, str], str] = {}

    def publish(self, task_id, value):
        if isinstance(value, list):
            return [self.publish(task_id, item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in {"screenshotPath", "tracePath"} and item:
                result[key] = self.upload(task_id, item)
            else:
                result[key] = self.publish(task_id, item)
        return result

    def upload(self, task_id, local_path):
        attempt = current_attempt.get()
        if attempt:
            attempt.check(task_id)
        path = Path(local_path).resolve()
        if (
            not path.is_relative_to(Path(self.config.artifacts_root_dir).resolve())
            or not path.is_file()
        ):
            raise ValueError("Artifact is missing or outside the task workspace")
        key = (task_id, str(path), _digest(path))
        cache = attempt.uploaded if attempt else self.uploaded
        if attempt:
            attempt.check(task_id)
        cached = cache.get(key)
        if cached is not None:
            return cached
        options = {"headers": attempt.headers} if attempt and attempt.headers else {}
        endpoint = f"/internal/ui-worker/tasks/{task_id}/files"
        ticket = self.request(
            "POST",
            endpoint + "/uploads",
            {
                "workerId": self.config.worker_id,
                "filename": path.name,
                "size": path.stat().st_size,
                "sha256": key[2],
            },
            **options,
        )
        try:
            with httpx.Client(timeout=300) as storage, path.open("rb") as source:
                if attempt:
                    attempt.check(task_id)
                response = storage.post(
                    ticket["upload"]["url"],
                    data=ticket["upload"]["fields"],
                    files={"file": (path.name, source)},
                )
                if not response.is_success:
                    raise ValueError("Artifact S3 upload failed")
        except httpx.HTTPError:
            raise ValueError("Artifact S3 upload transport failure") from None
        if attempt:
            attempt.check(task_id)
        completed = self.request(
            "POST",
            endpoint + f"/{ticket['fileId']}/complete",
            {"workerId": self.config.worker_id},
            **options,
        )
        if attempt:
            with attempt.lock:
                attempt.check(task_id)
                self._remember(cache, key, completed["path"])
        else:
            self._remember(cache, key, completed["path"])
        return completed["path"]

    @staticmethod
    def _remember(
        cache: dict[tuple[str, str, str], str], key: tuple[str, str, str], value: str
    ) -> None:
        if len(cache) >= MAX_UPLOAD_CACHE:
            cache.pop(next(iter(cache)))
        cache[key] = value

    def cleanup(self, task_id: str) -> None:
        # A local cleanup failure cannot undo an accepted completion.
        attempt = current_attempt.get()
        if attempt:
            with attempt.lock:
                attempt.check(task_id)
                attempt.closed = True
                cache = attempt.uploaded.copy()
                attempt.uploaded.clear()
        else:
            cache = self.uploaded
        for key in list(cache):
            if key[0] != task_id:
                continue
            del cache[key]
            path = Path(key[1])
            try:
                if path.is_file() and not path.is_symlink() and _digest(path) == key[2]:
                    path.unlink(missing_ok=True)
            except OSError as error:
                logger.warn(
                    "artifact cleanup failed",
                    {"taskId": task_id, "errorType": type(error).__name__},
                )
