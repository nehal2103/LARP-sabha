"""HTTP API. Run with: python -m gateway"""
import logging
import os
import secrets
from dataclasses import dataclass, field

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from mock_company.company import Company

from .checks import CAN_DISABLE
from .engine import Engine, EngineError
from .llm_check import MODEL, GeminiReviewer
from .models import (ActionRequest, ActionView, ApprovalDecision, ApprovalView, AuditView, Decision,
                     SessionRequest, SessionResponse)
from .store import Store

APPROVER = "manager1"  # the demo dashboard is always signed in as this manager


@dataclass
class Settings:
    app_key: str
    dashboard_key: str
    db_path: str = "trusttrace.db"
    approval_seconds: int = 900
    llm_check: bool = False
    gemini_key: str = field(default="", repr=False)
    llm_model: str = MODEL
    # For the benchmark's comparisons only. Set it in Python; never read it from the environment or a request.
    disabled_checks: frozenset[str] = frozenset()

    def __post_init__(self):
        if min(len(self.app_key), len(self.dashboard_key)) < 24 or self.app_key == self.dashboard_key:
            raise RuntimeError("Keys are missing or weak. Run: python -m gateway.make_env")
        if not isinstance(self.disabled_checks, frozenset) or self.disabled_checks - CAN_DISABLE:
            raise ValueError(f"disabled_checks must be a frozenset of: {', '.join(sorted(CAN_DISABLE))}")
        if self.disabled_checks:
            logging.getLogger("trusttrace").warning("UNSAFE, benchmark only. Checks turned off: %s",
                                                    ", ".join(sorted(self.disabled_checks)))

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(os.environ.get("TRUSTTRACE_APP_KEY", ""), os.environ.get("TRUSTTRACE_DASHBOARD_KEY", ""),
                   os.environ.get("TRUSTTRACE_DB", "trusttrace.db"),
                   llm_check=os.environ.get("TRUSTTRACE_LLM_CHECK", "") == "1",
                   gemini_key=os.environ.get("GEMINI_API_KEY", ""),
                   llm_model=os.environ.get("TRUSTTRACE_LLM_MODEL") or MODEL)


def create_app(settings: Settings | None = None, company: Company | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    reviewer = GeminiReviewer(settings.gemini_key, settings.llm_model) if settings.llm_check else None
    engine = Engine(Store(settings.db_path), company or Company(), settings.approval_seconds, reviewer=reviewer,
                    disabled_checks=settings.disabled_checks)
    app = FastAPI(title="TrustTrace gateway")
    bearer = HTTPBearer()

    def token(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> str:
        return credentials.credentials

    def is_key(given: str, key: str) -> bool:
        return secrets.compare_digest(given.encode(), key.encode())

    def finance_app(given: str = Depends(token)) -> None:
        if not is_key(given, settings.app_key):
            raise HTTPException(401, "Finance app key required")

    def dashboard(given: str = Depends(token)) -> str:
        if not is_key(given, settings.dashboard_key):
            raise HTTPException(401, "Dashboard key required")
        return APPROVER

    def agent(given: str = Depends(token)):
        session = engine.session_for(given)
        if session is None:
            raise HTTPException(401, "Agent token required")
        return session

    @app.exception_handler(EngineError)
    def engine_error(_: Request, error: EngineError):
        return JSONResponse({"detail": error.message}, error.code)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/v1/sessions", response_model=SessionResponse, dependencies=[Depends(finance_app)])
    def create_session(body: SessionRequest):
        session_id, agent_token = engine.create_session(body.user_id, body.goal)
        return SessionResponse(session_id=session_id, agent_token=agent_token)

    @app.post("/v1/actions", response_model=Decision)
    def propose(body: ActionRequest, session=Depends(agent)):
        return engine.propose(session, body)

    @app.get("/v1/actions", response_model=list[ActionView], dependencies=[Depends(dashboard)])
    def recent(limit: int = Query(50, ge=1, le=200)):
        return engine.recent(limit)

    @app.get("/v1/actions/{action_id}", response_model=ActionView | Decision)
    def get_action(action_id: str, given: str = Depends(token)):
        if is_key(given, settings.dashboard_key):
            return engine.view(action_id)
        return engine.decision(action_id, session_id=agent(given)["id"])

    @app.get("/v1/approvals", response_model=list[ApprovalView], dependencies=[Depends(dashboard)])
    def approvals():
        return engine.pending()

    @app.post("/v1/approvals/{approval_id}", response_model=ActionView)
    def resolve(approval_id: str, body: ApprovalDecision, approver: str = Depends(dashboard)):
        return engine.resolve(approval_id, approver, body)

    @app.get("/v1/audit", response_model=AuditView, dependencies=[Depends(dashboard)])
    def audit():
        valid, entries = engine.audit()
        return AuditView(chain_valid=valid, entries=entries)

    return app
