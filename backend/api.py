"""FastAPI backend for Paper Prep Tutor. Also serves the web page in frontend/.

On startup, initializes SQLite, recovers any interrupted tasks left in 'running'
state after a restart, and starts the task execution loop.
"""

from __future__ import annotations

import io
import mimetypes
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import config, db, digest, scheduler, service

MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_PAPER_CHARS = 200_000

bg_scheduler = scheduler.BackgroundScheduler(poll_interval=1.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    bg_scheduler.start()
    try:
        yield
    finally:
        bg_scheduler.stop()


app = FastAPI(title="Paper Prep Tutor", version="1.0.0", lifespan=lifespan)


class ObjectiveCreate(BaseModel):
    title: str = Field(default="Paper study objective", max_length=200)
    paper_text: str = Field(default="", max_length=MAX_PAPER_CHARS)
    deadline_day: int = Field(ge=1, le=90, default=7)
    hours_per_day: float = Field(gt=0, le=16, default=2.0)


class QuizSubmission(BaseModel):
    concept: str
    answers: list[int]
    memory_check: bool = False


class ClockAdvance(BaseModel):
    days: int = Field(ge=1, le=30, default=1)


class DeadlineUpdate(BaseModel):
    deadline_day: int = Field(ge=1, le=90)


class ApprovalRequest(BaseModel):
    kind: str
    summary: str
    concept: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecision(BaseModel):
    approved: bool
    note: str = ""
    start_at: datetime | None = Field(default=None, description="First study session; calendar requests only")


class FailureInjection(BaseModel):
    kind: str = Field(pattern="^(ai|verify|source)$")


class DigestCreate(BaseModel):
    topic: str = Field(max_length=200)
    weekday: int | None = Field(ge=0, le=6, default=0, description="0 is Monday; null is every day")
    time: str = "09:00"
    timezone: str = "UTC"
    lookback_days: int = Field(ge=1, le=60, default=7)
    max_papers: int = Field(ge=1, le=10, default=5)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/state")
def get_state(objective_id: int | None = None) -> dict[str, Any]:
    return service.get_state(objective_id)


def read_pdf(data: bytes) -> dict[str, Any]:
    """Extract the selectable text of a PDF."""
    from pypdf import PdfReader

    try:
        pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]
    except Exception as exc:  # pypdf raises many kinds of error on damaged or locked files
        raise ValueError("This file could not be read as a PDF.") from exc
    text = "\n".join(pages).strip()
    if not text:
        raise ValueError("This PDF has no selectable text. It may be a scan. Paste the text instead.")
    return {"text": text[:MAX_PAPER_CHARS], "pages": len(pages), "shortened": len(text) > MAX_PAPER_CHARS}


@app.post("/papers/text")
async def paper_text(request: Request) -> dict[str, Any]:
    """Read an uploaded PDF, sent as the raw request body, and return its text. Nothing is stored."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail="This PDF is larger than 40 MB.")
    try:
        return await run_in_threadpool(read_pdf, bytes(data))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives")
def create_objective(body: ObjectiveCreate) -> dict[str, Any]:
    try:
        obj = service.create_objective(
            title=body.title,
            paper_text=body.paper_text,
            deadline_day=body.deadline_day,
            hours_per_day=body.hours_per_day,
        )
        return {"objective_id": obj["id"], "objective": {k: v for k, v in obj.items() if k != "paper_text"}}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/quiz")
def submit_quiz(objective_id: int, body: QuizSubmission) -> dict[str, Any]:
    try:
        return service.submit_quiz(objective_id, body.concept, body.answers, body.memory_check)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/clock/advance")
def advance_clock(objective_id: int, body: ClockAdvance) -> dict[str, Any]:
    try:
        return service.advance_clock(objective_id, body.days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/day/complete")
def complete_day(objective_id: int) -> dict[str, Any]:
    try:
        return service.complete_day(objective_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/deadline")
def move_deadline(objective_id: int, body: DeadlineUpdate) -> dict[str, Any]:
    try:
        return service.move_deadline(objective_id, body.deadline_day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/approvals")
def create_approval(objective_id: int, body: ApprovalRequest) -> dict[str, Any]:
    try:
        return service.request_approval(objective_id, body.kind, body.summary, body.concept, body.details)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/approvals/{approval_id}/decide")
def decide_approval(approval_id: int, body: ApprovalDecision) -> dict[str, Any]:
    try:
        return service.decide_approval(approval_id, body.approved, body.note, body.start_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/objectives/{objective_id}/calendar.ics")
def get_calendar(objective_id: int) -> FileResponse:
    calendar = service.get_calendar(objective_id)
    if not calendar:
        raise HTTPException(status_code=404, detail="No calendar file has been approved for this plan.")
    return FileResponse(calendar["path"], media_type="text/calendar", filename=calendar["name"])


@app.post("/tasks/{task_id}/retry")
def retry_task(task_id: int) -> dict[str, Any]:
    try:
        return service.retry_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/digests")
def list_digests() -> dict[str, Any]:
    return {
        "ai_enabled": not config.is_mock_mode(),
        "sample_data": not digest.live_search(),
        "digests": digest.list_digests(),
    }


@app.post("/digests")
def create_digest(body: DigestCreate) -> dict[str, Any]:
    try:
        return digest.create_digest(
            topic=body.topic,
            time_of_day=body.time,
            timezone=body.timezone,
            weekday=body.weekday,
            lookback_days=body.lookback_days,
            max_papers=body.max_papers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/digests/{digest_id}/run")
def run_digest_now(digest_id: int) -> dict[str, Any]:
    try:
        return digest.run_now(digest_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/digests/{digest_id}/pause")
def pause_digest(digest_id: int) -> dict[str, Any]:
    try:
        return digest.pause_digest(digest_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/digests/{digest_id}/resume")
def resume_digest(digest_id: int) -> dict[str, Any]:
    try:
        return digest.resume_digest(digest_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/digests/papers")
def list_suggested_papers(limit: int = 10) -> dict[str, Any]:
    return {"papers": digest.list_suggested_papers(limit=max(1, min(limit, 50)))}


@app.get("/digests/runs/{run_id}/report.md", response_class=PlainTextResponse)
def get_digest_report(run_id: int) -> str:
    try:
        return digest.get_report(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/scheduler/step")
def step_once(objective_id: int | None = None) -> dict[str, bool]:
    return {"worked": scheduler.step(objective_id)}


@app.get("/report")
def get_report(objective_id: int | None = None) -> dict[str, Any]:
    return service.get_readiness_report(objective_id)


@app.get("/report.md", response_class=PlainTextResponse)
def get_report_markdown(objective_id: int | None = None) -> str:
    return service.format_report_markdown(service.get_readiness_report(objective_id))


class PageFiles(StaticFiles):
    """Serves the web page, asking browsers to check for a newer copy on every visit."""

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Windows can list .js as plain text, which browsers refuse to run.
mimetypes.add_type("text/javascript", ".js")
# Added last, so it only answers addresses that no route above uses.
app.mount("/", PageFiles(directory=config.ROOT_DIR / "frontend", html=True), name="page")
