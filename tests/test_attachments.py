import asyncio

import pytest

import freshdesk_mcp.server as server
from freshdesk_mcp.freshdesk_client import (
    MAX_ATTACHMENTS_BYTES,
    Attachment,
    _build_attachment_files,
    ensure_attachments_within_limit,
)


def test_from_path_reads_name_and_bytes(tmp_path):
    f = tmp_path / "report.csv"
    f.write_bytes(b"a,b\n1,2\n")
    a = Attachment.from_path(str(f))
    assert (a.name, a.content, a.size) == ("report.csv", b"a,b\n1,2\n", 8)


def test_from_path_missing_file():
    with pytest.raises(FileNotFoundError):
        Attachment.from_path("/nope/missing.pdf")


def test_limit_is_enforced():
    ensure_attachments_within_limit([Attachment("ok.bin", b"x" * MAX_ATTACHMENTS_BYTES)])
    with pytest.raises(ValueError, match="20 MB"):
        ensure_attachments_within_limit(
            [Attachment("a.bin", b"x" * MAX_ATTACHMENTS_BYTES), Attachment("b.bin", b"x")]
        )


def test_build_files_guesses_content_type():
    files = _build_attachment_files([Attachment("shot.png", b"png"), Attachment("blob", b"?")])
    assert files[0] == ("attachments[]", ("shot.png", b"png", "image/png"))
    assert files[1][1][2] == "application/octet-stream"


def test_collect_attachments_merges_paths_and_urls(tmp_path, monkeypatch):
    f = tmp_path / "note.txt"
    f.write_text("hi")

    async def fake_download(url, name=None):
        return Attachment("from_url.png", b"img")

    monkeypatch.setattr(server, "download_attachment", fake_download)
    files = asyncio.run(server._collect_attachments([str(f)], ["https://example.com/x.png"]))
    assert [a.name for a in files] == ["note.txt", "from_url.png"]
    assert server._describe_attachments(files) == [
        {"name": "note.txt", "size_kb": 0.0},
        {"name": "from_url.png", "size_kb": 0.0},
    ]


def test_collect_attachments_none():
    assert asyncio.run(server._collect_attachments(None, None)) is None
