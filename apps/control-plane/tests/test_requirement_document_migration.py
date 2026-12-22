from sqlalchemy import func, select
from support.stored_files import files as files
from support.stored_files import longtext_sqlite as longtext_sqlite

from testing_agent.models.requirement import Requirement
from testing_agent.models.stored_file import StoredFile
from testing_agent.services.requirement_document_migration import (
    migrate_text_requirements,
    plain_text_to_rich_html,
)


def test_plain_text_to_rich_html_escapes_and_keeps_paragraphs():
    html = plain_text_to_rich_html("第一段 <script>alert(1)</script>\n换行\n\n第二段")

    assert "<p>第一段 &lt;script&gt;alert(1)&lt;/script&gt;<br>换行</p>" in html
    assert "<p>第二段</p>" in html
    assert "<script>" not in html


async def test_dry_run_reports_without_writing(files):
    requirement = await files.session.scalar(
        select(Requirement).where(Requirement.requirement_id == "r")
    )
    requirement.document_type = "text"
    requirement.document_content = "历史纯文本"
    requirement.document_filename = "requirement.txt"
    await files.session.commit()

    results = await migrate_text_requirements(files, apply=False)

    assert results == [
        {
            "requirementId": "r",
            "name": "existing",
            "status": "would_convert",
            "filename": "requirement.html",
            "sourceBytes": len("历史纯文本".encode()),
            "htmlBytes": len("<p>历史纯文本</p>".encode()),
        }
    ]
    await files.session.refresh(requirement)
    assert requirement.document_type == "text"
    assert requirement.document_content == "历史纯文本"


async def test_apply_converts_legacy_text_to_attached_rich_text(files):
    requirement = await files.session.scalar(
        select(Requirement).where(Requirement.requirement_id == "r")
    )
    requirement.document_type = "text"
    requirement.document_content = "第一段\n\n第二段"
    requirement.document_filename = "requirement.txt"
    await files.session.commit()

    results = await migrate_text_requirements(files, apply=True)

    assert results[0]["status"] == "converted"
    file_id = results[0]["fileId"]
    await files.session.refresh(requirement)
    assert requirement.document_type == "richtext"
    assert requirement.document_file_id == file_id
    assert requirement.document_filename == "requirement.html"
    assert requirement.document_content == ""
    assert requirement.document_download_url == "/v1/requirements/r/download"
    row = await files.get(file_id)
    assert row.status == "attached"
    assert row.purpose == "requirement"
    assert row.resource_type == "requirement"
    assert row.resource_id == "r"
    assert files.storage.read_text(row.object_key) == "<p>第一段</p><p>第二段</p>"


async def test_migration_is_idempotent(files):
    requirement = await files.session.scalar(
        select(Requirement).where(Requirement.requirement_id == "r")
    )
    requirement.document_type = "text"
    requirement.document_content = "历史纯文本"
    await files.session.commit()

    await migrate_text_requirements(files, apply=True)
    results = await migrate_text_requirements(files, apply=True)

    assert results == []
    count = await files.session.scalar(
        select(func.count()).select_from(StoredFile).where(StoredFile.purpose == "requirement")
    )
    assert count == 1


async def test_migration_does_not_overwrite_edits_during_verification(files, monkeypatch):
    from sqlalchemy import update

    session = files.session
    req = await session.scalar(select(Requirement).where(Requirement.requirement_id == "r"))
    req.document_type = "text"
    req.document_content = "旧内容"
    await session.commit()
    complete = files.complete

    async def edit_after_verification(owner, file_id):
        result = await complete(owner, file_id)
        await session.execute(
            update(Requirement)
            .where(Requirement.requirement_id == "r")
            .values(document_content="新内容")
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        return result

    monkeypatch.setattr(files, "complete", edit_after_verification)
    results = await migrate_text_requirements(files, apply=True)
    assert results[0]["status"] == "failed"
    await session.refresh(req)
    assert req.document_content == "新内容"
    assert req.document_type == "text"
    assert not req.document_file_id
    assert await session.scalar(select(StoredFile.status)) == "ready"


async def test_migration_failure_does_not_print_storage_details(files, monkeypatch, caplog):
    req = await files.session.scalar(select(Requirement).where(Requirement.requirement_id == "r"))
    req.document_type = "text"
    req.document_content = "旧内容"
    await files.session.commit()

    async def failure(*args, **kwargs):
        raise RuntimeError("private-storage-detail")

    monkeypatch.setattr(files, "initiate", failure)
    results = await migrate_text_requirements(files, apply=True)
    assert results[0]["error"] == "RuntimeError"
    assert "private-storage-detail" not in caplog.text
    assert "requirement_id=r" in caplog.text
