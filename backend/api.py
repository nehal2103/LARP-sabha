"""FastAPI backend for the Paper Prerequisite Tutor Agent (PS09).

On startup, initializes SQLite, recovers any tasks left in 'running' state after a
forced stop/restart, and launches the background scheduler loop.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from backend import db, scheduler, service

bg_scheduler = scheduler.BackgroundScheduler(poll_interval=1.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    bg_scheduler.start()
    try:
        yield
    finally:
        bg_scheduler.stop()


app = FastAPI(title="Paper Prerequisite Tutor Agent", version="1.0.0", lifespan=lifespan)


class ObjectiveCreate(BaseModel):
    title: str = Field(default="Paper study objective", max_length=200)
    paper_text: str = Field(default="", max_length=200_000)
    deadline_day: int = Field(ge=1, le=90, default=7)
    hours_per_day: float = Field(gt=0, le=16, default=2.0)


class QuizSubmission(BaseModel):
    concept: str
    answers: list[int]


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


class FailureInjection(BaseModel):
    kind: str = Field(pattern="^(ai|verify|source)$")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/state")
def get_state(objective_id: int | None = None) -> dict[str, Any]:
    return service.get_state(objective_id)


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
        return service.submit_quiz(objective_id, body.concept, body.answers)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/objectives/{objective_id}/clock/advance")
def advance_clock(objective_id: int, body: ClockAdvance) -> dict[str, Any]:
    try:
        return service.advance_clock(objective_id, body.days)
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
        return service.decide_approval(approval_id, body.approved, body.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/tasks/{task_id}/retry")
def retry_task(task_id: int) -> dict[str, Any]:
    try:
        return service.retry_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/scheduler/step")
def step_once(objective_id: int | None = None) -> dict[str, bool]:
    return {"worked": scheduler.step(objective_id)}


@app.post("/debug/inject-failure")
def inject_failure(body: FailureInjection) -> dict[str, Any]:
    flag_map = {
        "ai": "fail_next_ai",
        "verify": "fail_next_verify",
        "source": "fail_next_source",
    }
    flag = flag_map[body.kind]
    db.set_flag(flag, True)
    obj = db.active_objective()
    db.log(
        f"Failure injection armed: next '{body.kind}' step will fail.",
        objective_id=obj["id"] if obj else None,
        level="warning",
        category="debug",
    )
    return {"armed": body.kind}


@app.get("/report")
def get_report(objective_id: int | None = None) -> dict[str, Any]:
    return service.get_readiness_report(objective_id)


@app.get("/report.md", response_class=PlainTextResponse)
def get_report_markdown(objective_id: int | None = None) -> str:
    return service.format_report_markdown(service.get_readiness_report(objective_id))
