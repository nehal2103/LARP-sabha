"""Tests for the web page the backend serves, and for reading uploaded PDFs."""

from __future__ import annotations

import asyncio
import re

import pytest
from fastapi import HTTPException

from backend import api, config, db, scheduler, service


def _pdf(text: str) -> bytes:
    stream = f"BT /F1 18 Tf 60 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj" % number + body + b"endobj\n"
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start


def _get(path: str) -> tuple[int, dict[str, str], bytes]:
    """Ask the app for an address directly, without starting a server."""
    sent: list[dict] = []

    asked = []

    async def receive():
        if asked:
            await asyncio.sleep(3600)  # the visitor stays connected; cancelled once the answer is sent
        asked.append(True)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"", "headers": [],
        "client": ("test", 1), "server": ("test", 80),
    }
    asyncio.run(api.app(scope, receive, send))
    headers = {k.decode(): v.decode() for k, v in sent[0]["headers"]}
    return sent[0]["status"], headers, b"".join(m.get("body", b"") for m in sent[1:])


def test_page_and_all_its_files_are_served():
    status, headers, body = _get("/")
    assert status == 200 and headers["content-type"].startswith("text/html")
    assert headers["cache-control"] == "no-cache"
    for name in re.findall(r'(?:src|href)="([\w.]+)"', body.decode()):
        assert _get(f"/{name}")[0] == 200, name


def test_scripts_are_sent_as_scripts():
    for script in (config.ROOT_DIR / "frontend").glob("*.js"):
        assert _get(f"/{script.name}")[1]["content-type"].startswith("text/javascript")


def test_page_does_not_hide_the_api_or_expose_the_project():
    assert _get("/health")[2] == b'{"status":"ok"}'
    for path in ("/.env", "/../.env", "/..%2f.env", "/tutor.db", "/backend/api.py"):
        assert _get(path)[0] == 404


def test_pdf_text_is_read():
    assert api.read_pdf(_pdf("Hello paper")) == {"text": "Hello paper", "pages": 1, "shortened": False}


def test_very_long_papers_are_shortened(monkeypatch):
    monkeypatch.setattr(api, "MAX_PAPER_CHARS", 5)
    assert api.read_pdf(_pdf("Hello paper"))["text"] == "Hello"
    assert api.read_pdf(_pdf("Hello paper"))["shortened"]


@pytest.mark.parametrize("data, message", [(b"not a pdf", "could not be read"), (b"", "could not be read"), (_pdf(""), "no selectable text")])
def test_unusable_pdfs_are_explained(data, message):
    with pytest.raises(ValueError, match=message):
        api.read_pdf(data)


def test_oversized_upload_is_refused(monkeypatch):
    monkeypatch.setattr(api, "MAX_PDF_BYTES", 10)

    class Upload:
        async def stream(self):
            yield b"x" * 8
            yield b"x" * 8

    with pytest.raises(HTTPException) as error:
        asyncio.run(api.paper_text(Upload()))
    assert error.value.status_code == 413


def test_state_lists_the_coming_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "page.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    oid = service.create_objective("Paper", "text", 7, 2.0)["id"]
    scheduler.step(oid)
    state = service.get_state(oid)
    assert [{"name": s["name"], "hours": s["hours"]} for s in state["sessions"] if s["day"] == 0] == state["today"]
