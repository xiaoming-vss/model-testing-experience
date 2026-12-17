import asyncio
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from support.stored_files import files as files
from support.stored_files import upload

from testing_agent.core.errors import AppError
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.stored_file import StoredFile
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.stored_file_cleanup import StoredFileCleanup


@pytest.mark.asyncio
async def test_cleanup_releases_transaction_and_excludes_other_cleaners_and_attach(
    files, monkeypatch
):
    row, _ = await upload(files)
    await files.complete("owner", row.file_id)
    file_id = row.file_id
    row.expires_at = naive_utcnow() - timedelta(hours=1)
    await files.session.commit()
    started, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    original = files.storage.delete
    calls = []

    def delete(key):
        assert not files.session.in_transaction()
        calls.append(key)
        if len(calls) == 1:
            loop.call_soon_threadsafe(started.set)
            assert release.wait(10)
        return original(key)

    monkeypatch.setattr(files.storage, "delete", delete)
    task = asyncio.create_task(files.cleanup())
    try:
        await asyncio.wait_for(started.wait(), 3)
        async with async_sessionmaker(files.session.bind, expire_on_commit=False)() as session:
            other = StoredFileService(session, files.settings, files.storage)
            assert await other.cleanup() == {"deleted": 0, "failed": 0}
            with pytest.raises(AppError):
                await other.attach("owner", file_id, "p", "requirement", "r", purpose="requirement")
            await session.rollback()
        release.set()
        assert await task == {"deleted": 1, "failed": 0}
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_expired_cleanup_claim_recovery_rejects_old_receipt(files):
    row, _ = await upload(files)
    file_id = row.file_id
    row.expires_at = naive_utcnow() - timedelta(hours=1)
    await files.session.commit()
    cleaner = StoredFileCleanup(files.session, files.settings, files.storage)
    old = (await cleaner.claim(staging=False))[0]
    row = await files.get(file_id)
    row.cleanup_until = naive_utcnow() - timedelta(seconds=1)
    await files.session.commit()
    current = (await cleaner.claim(staging=False))[0]
    assert old.generation != current.generation
    assert not await cleaner.finish(old)
    assert await cleaner.run_claims([old]) == (0, 0)
    assert (await files.get(file_id)).cleanup_id == current.generation
    await files.session.commit()
    assert await cleaner.run_claims([current]) == (1, 0)
    assert (
        await files.session.scalar(select(StoredFile).where(StoredFile.file_id == file_id)) is None
    )


@pytest.mark.asyncio
async def test_expired_unverified_bug_upload_is_not_promoted_to_history(files):
    row, _ = await upload(files, purpose="attachment")
    file_id = row.file_id
    row.resource_type, row.resource_id = "bug", "bug-1"
    row.expires_at = naive_utcnow() - timedelta(hours=1)
    await files.session.commit()
    assert await files.cleanup() == {"deleted": 1, "failed": 0}
    assert (
        await files.session.scalar(select(StoredFile).where(StoredFile.file_id == file_id)) is None
    )


@pytest.mark.asyncio
async def test_only_final_cleanup_retires_settled_publication(files):
    from testing_agent.models.file_verification import FileVerification

    row, _ = await upload(files)
    await files.complete("owner", row.file_id)
    row.expires_at = naive_utcnow() - timedelta(hours=1)
    await files.session.commit()
    cleaner = StoredFileCleanup(files.session, files.settings, files.storage)
    claim = (await cleaner.claim(staging=False))[0]
    assert await cleaner.finish(claim, failed=True)
    assert await files.session.scalar(select(FileVerification)) is not None
    assert await files.cleanup() == {"deleted": 1, "failed": 0}
    assert await files.session.scalar(select(FileVerification)) is None
