import html
import io
import os
import re
import time
import uuid
from typing import Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sklearn.model_selection import train_test_split

from auth import (
    COOKIE_NAME,
    JWT_EXPIRY_DAYS,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from db import (
    create_user,
    get_file_record,
    get_user_by_username,
    init_db,
    list_files_for_user,
    record_uploaded_file,
    update_uploaded_file_stats,
)
from pipeline.corrector import CorrectorAgent
from pipeline.detectors import DetectorsAgent
from pipeline.image_checker import ImageConsistencyChecker
from pipeline.llm_verifier import GeminiVerifier
from pipeline.models import ChangeLogEntry
from pipeline.profiler import ProfilerAgent
from pipeline.verifier import VerifierAgent

app = FastAPI(title="Multi-Agent Data Quality Management")

OUTPUT_ROOT = os.path.join("outputs", "web")
UPLOAD_ROOT = "uploads"
os.makedirs(OUTPUT_ROOT, exist_ok=True)
os.makedirs(UPLOAD_ROOT, exist_ok=True)
init_db()

# In-memory working state for active review queues (NOT stored in SQLite)
SESSIONS: Dict[str, dict] = {}

BASE_STYLE = """
<style>
  body { font-family: system-ui, -apple-system, sans-serif; max-width: 1100px; margin: 24px auto; padding: 0 16px; color: #1f2937; background: #f9fafb; }
  h1, h2 { color: #111827; }
  .card { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 20px; margin-bottom: 20px; }
  .auth-card { max-width: 420px; margin: 60px auto; }
  .btn { display: inline-block; padding: 8px 14px; border-radius: 6px; border: 1px solid #2563eb; background: #2563eb; color: #fff; text-decoration: none; cursor: pointer; font-size: 14px; }
  .btn-secondary { background: #fff; color: #2563eb; }
  .btn-ai { background: #7c3aed; border-color: #7c3aed; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 10px; }
  th, td { border: 1px solid #e5e7eb; padding: 6px 8px; text-align: left; }
  th { background: #f3f4f6; }
  .stats { display: flex; flex-wrap: wrap; gap: 12px; }
  .stat { background: #f3f4f6; padding: 10px 14px; border-radius: 6px; min-width: 120px; }
  .stat b { display: block; font-size: 18px; color: #111827; }
  .muted { color: #6b7280; font-size: 13px; }
  .err { background: #fef2f2; border: 1px solid #dc2626; color: #991b1b; padding: 10px 12px; border-radius: 6px; margin-bottom: 12px; font-size: 13px; }
  .scroll-x { overflow-x: auto; }
  label { display: block; margin: 8px 0 4px; font-weight: 600; }
  input[type=text], input[type=password], input[type=file] { padding: 8px; width: 100%; max-width: 400px; box-sizing: border-box; border: 1px solid #d1d5db; border-radius: 6px; }
  .topbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
</style>
"""


def _esc(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    return html.escape(str(val))


def _safe_filename(name: str) -> str:
    base = os.path.basename(name or "upload.csv")
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)


def _save_session_files(session_id: str, sess: dict) -> None:
    sdir = os.path.join(OUTPUT_ROOT, session_id)
    os.makedirs(sdir, exist_ok=True)
    sess["corrected_df"].to_csv(os.path.join(sdir, "corrected.csv"), index=False)
    pd.DataFrame([vars(c) for c in sess["change_log"]]).to_csv(
        os.path.join(sdir, "change_log.csv"), index=False
    )
    if sess["human_review"]:
        pd.DataFrame([vars(c) for c in sess["human_review"]]).to_csv(
            os.path.join(sdir, "human_review.csv"), index=False
        )


def _auth_page(mode: str, error: Optional[str] = None) -> HTMLResponse:
    is_login = mode == "login"
    title = "Login" if is_login else "Create Account"
    action = "/login" if is_login else "/register"
    switch_text = (
        "Don't have an account? <a href='/register'>Register</a>"
        if is_login
        else "Already have an account? <a href='/login'>Login</a>"
    )
    err_html = f"<div class='err'>{_esc(error)}</div>" if error else ""
    return HTMLResponse(
        f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>{title} - Multi-Agent Data Quality</title>{BASE_STYLE}</head>
<body>
  <div class="card auth-card">
    <h1 style="margin-top:0;">{title}</h1>
    <p class="muted">Multi-Agent Data Quality Management (JWT Auth, 2-day expiry)</p>
    {err_html}
    <form action="{action}" method="post">
      <label for="username">Username</label>
      <input type="text" id="username" name="username" required autocomplete="username">
      <label for="password">Password</label>
      <input type="password" id="password" name="password" required autocomplete="current-password">
      <div style="margin-top:16px;">
        <button type="submit" class="btn" style="width:100%;">{title}</button>
      </div>
    </form>
    <p class="muted" style="margin-top:14px; text-align:center;">{switch_text}</p>
  </div>
</body>
</html>"""
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=303)
    return _auth_page("login")


@app.post("/login")
def login(username: str = Form(...), password: str = Form(...)):
    uname = username.strip()
    user = get_user_by_username(uname)
    if not user or not verify_password(password, user["password_hash"]):
        return _auth_page("login", error="Invalid username or password.")

    token = create_access_token(user["id"], user["username"])
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=JWT_EXPIRY_DAYS * 86400,
        httponly=True,
        samesite="lax",
    )
    return resp


@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=303)
    return _auth_page("register")


@app.post("/register")
def register(username: str = Form(...), password: str = Form(...)):
    uname = username.strip()
    if len(uname) < 3 or len(password) < 6:
        return _auth_page("register", error="Username must be >= 3 chars and password >= 6 chars.")
    user_id = create_user(uname, hash_password(password))
    if user_id is None:
        return _auth_page("register", error="Username is already taken.")

    token = create_access_token(user_id, uname)
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=JWT_EXPIRY_DAYS * 86400,
        httponly=True,
        samesite="lax",
    )
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    files = list_files_for_user(user["id"])
    history_rows = ""
    if files:
        rows_html = []
        for f in files:
            sid = f["session_id"]
            open_link = (
                f"<a href='/session/{sid}'>Open</a> &nbsp;|&nbsp; "
                if sid in SESSIONS
                else ""
            )
            dl_link = f"<a href='/download/{sid}/corrected.csv'>Download</a>"
            rows_html.append(
                f"<tr>"
                f"<td>{_esc(f['original_filename'])}</td>"
                f"<td><code>{_esc(f['stored_filename'])}</code></td>"
                f"<td>{f['rows_before']} → {f['rows_after']}</td>"
                f"<td>{f['avg_quality_before']} → {f['avg_quality_after']}</td>"
                f"<td>{f['issues_detected']}</td>"
                f"<td>{_esc(f['review_mode'])}</td>"
                f"<td>{_esc(f['status'])}</td>"
                f"<td>{open_link}{dl_link}</td>"
                f"</tr>"
            )
        history_rows = f"""
        <div class="card">
          <h2>Your Uploaded CSV Files</h2>
          <div class="scroll-x">
            <table>
              <thead>
                <tr><th>Original Name</th><th>Stored File (with User ID)</th><th>Rows</th><th>Avg Quality</th><th>Issues</th><th>Mode</th><th>Status</th><th>Actions</th></tr>
              </thead>
              <tbody>{''.join(rows_html)}</tbody>
            </table>
          </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Multi-Agent Data Quality</title>{BASE_STYLE}</head>
<body>
  <div class="topbar">
    <h1>Multi-Agent Data Quality Management</h1>
    <div>
      <span class="muted" style="margin-right:10px;">Signed in as <b>{_esc(user['username'])}</b> (ID: {user['id']})</span>
      <a href="/logout" class="btn btn-secondary">Logout</a>
    </div>
  </div>
  <div class="card">
    <h2>Upload a CSV Dataset</h2>
    <p class="muted">Raw uploaded files are saved separately in <code>uploads/</code> prefixed with your user ID. High-confidence fixes are auto-applied; ambiguous fixes go to Human Review or the AI Agent (GeminiVerifier).</p>
    <form action="/upload" method="post" enctype="multipart/form-data">
      <label for="file">CSV or Excel File (.csv, .xlsx)</label>
      <input type="file" id="file" name="file" accept=".csv,.xlsx,.xls" required>

      <label for="target_col">Target Column (optional, for Cleanlab label-noise detection)</label>
      <input type="text" id="target_col" name="target_col" placeholder="e.g. returned">

      <label>How should ambiguous fixes be reviewed?</label>
      <div style="margin: 8px 0 12px;">
        <input type="radio" id="mode_human" name="review_mode" value="human" checked>
        <label for="mode_human" style="display:inline; font-weight:normal;">Human Review (inspect and accept/reject manually)</label><br>
        <input type="radio" id="mode_ai" name="review_mode" value="ai">
        <label for="mode_ai" style="display:inline; font-weight:normal;">AI Agent Review (send ambiguous fixes to GeminiVerifier)</label>
      </div>

      <label>Image Processing (optional)</label>
      <div style="margin: 8px 0 16px;">
        <input type="checkbox" id="check_images" name="check_images" value="true">
        <label for="check_images" style="display:inline; font-weight:normal;">Check image columns for object consistency (flags mismatches for Human Review)</label><br>
        <span class="muted">Expected object (optional, e.g. tiger):</span>
        <input type="text" name="expected_object" placeholder="leave blank for similarity check" style="width:220px; display:inline; margin:6px 12px 0 6px;">
        <span class="muted">Min score (recommended: 0.60):</span>
        <input type="text" name="image_threshold" value="0.60" style="width:70px; display:inline; margin-left:6px;">
      </div>

      <button type="submit" class="btn">Upload &amp; Clean CSV</button>
    </form>
  </div>
  {history_rows}
</body>
</html>"""


@app.post("/upload")
async def upload_csv(
    request: Request,
    file: UploadFile = File(...),
    target_col: str = Form(""),
    review_mode: str = Form("human"),
    check_images: str = Form(""),
    expected_object: str = Form(""),
    image_threshold: str = Form("0.60"),
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    fname_low = (file.filename or "").lower()
    if not fname_low.endswith((".csv", ".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Please upload a .csv or .xlsx file.")

    contents = await file.read()
    raw_df = None
    last_err = None

    if fname_low.endswith((".xlsx", ".xls")) or contents[:4] == b"PK\x03\x04":
        try:
            raw_df = pd.read_excel(io.BytesIO(contents), dtype=str).fillna("")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to read Excel file: {e}")
    else:
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                raw_df = pd.read_csv(io.BytesIO(contents), dtype=str, keep_default_na=False, encoding=enc)
                break
            except UnicodeDecodeError as e:
                last_err = e
            except pd.errors.ParserError:
                raw_df = pd.read_csv(
                    io.BytesIO(contents),
                    dtype=str,
                    keep_default_na=False,
                    encoding=enc,
                    engine="python",
                    on_bad_lines="skip",
                )
                break
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to read CSV: {e}")
        if raw_df is None:
            raise HTTPException(status_code=400, detail=f"Failed to read CSV: {last_err}")

    session_id = str(uuid.uuid4())[:8]
    safe_name = _safe_filename(file.filename)
    stored_filename = f"u{user['id']}_{session_id}_{safe_name}"
    stored_path = os.path.join(UPLOAD_ROOT, stored_filename)
    with open(stored_path, "wb") as fp:
        fp.write(contents)

    t_col: Optional[str] = target_col.strip() or None
    if t_col and t_col not in raw_df.columns:
        t_col = None

    use_llm = review_mode == "ai"
    t0 = time.perf_counter()

    profiler = ProfilerAgent()
    profiles = profiler.profile(raw_df)

    detectors = DetectorsAgent()
    issues = detectors.detect(raw_df, profiles, target_col=t_col)

    train_idx = raw_df.index
    if len(raw_df) >= 4:
        train_idx, _ = train_test_split(raw_df.index, test_size=0.25, random_state=42)

    corrector = CorrectorAgent()
    _, proposed_fixes = corrector.propose_fixes(
        raw_df, profiles, issues, train_indices=train_idx, target_col=t_col
    )

    verifier = VerifierAgent(confidence_threshold=0.85, use_llm=use_llm)
    corrected_df, change_log, human_review, scores_before, scores_after = (
        verifier.verify_and_apply(raw_df, proposed_fixes, profiles)
    )

    if check_images == "true":
        try:
            thresh = float(image_threshold)
        except ValueError:
            thresh = 0.60
        is_excel = fname_low.endswith((".xlsx", ".xls")) or contents[:4] == b"PK\x03\x04"
        img_entries = ImageConsistencyChecker(
            threshold=thresh,
            expected_object=expected_object,
        ).check_dataframe(
            raw_df,
            excel_bytes=contents if is_excel else None,
        )
        if img_entries:
            change_log.extend(img_entries)
            human_review.extend(img_entries)

    elapsed = round(time.perf_counter() - t0, 3)
    avg_before = round(float(scores_before.mean()), 4) if len(scores_before) else 0.0
    avg_after = round(float(scores_after.mean()), 4) if len(scores_after) else 0.0

    record_uploaded_file(
        session_id=session_id,
        user_id=user["id"],
        original_filename=file.filename,
        stored_filename=stored_filename,
        stored_path=stored_path,
        rows_before=len(raw_df),
        rows_after=len(corrected_df),
        cols=len(raw_df.columns),
        target_col=t_col,
        review_mode=review_mode,
        avg_quality_before=avg_before,
        avg_quality_after=avg_after,
        issues_detected=len(issues),
        status="needs_review" if human_review else "completed",
    )

    sess = {
        "user_id": user["id"],
        "filename": file.filename,
        "stored_filename": stored_filename,
        "raw_df": raw_df,
        "corrected_df": corrected_df,
        "profiles": profiles,
        "change_log": change_log,
        "human_review": human_review,
        "avg_before": avg_before,
        "avg_after": avg_after,
        "issues_detected": len(issues),
        "fixes_proposed": len(proposed_fixes),
        "elapsed": elapsed,
        "review_mode": review_mode,
        "llm_warning": verifier.last_llm_error,
    }
    SESSIONS[session_id] = sess
    _save_session_files(session_id, sess)

    return RedirectResponse(url=f"/session/{session_id}", status_code=303)


@app.get("/session/{session_id}", response_class=HTMLResponse)
def view_session(session_id: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    sess = SESSIONS.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    if sess["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied.")

    change_log: List[ChangeLogEntry] = sess["change_log"]
    human_review: List[ChangeLogEntry] = sess["human_review"]
    corrected_df: pd.DataFrame = sess["corrected_df"]

    auto_applied = sum(1 for c in change_log if c.status == "auto_applied")
    rejected = sum(1 for c in change_log if c.status == "rejected")

    llm_warning = sess.pop("llm_warning", None)
    popup_html = ""
    if llm_warning:
        safe_msg = html.escape(llm_warning)
        js_msg = llm_warning.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
        popup_html = f"""
        <div id="llm-popup" style="position:fixed; top:0; left:0; right:0; bottom:0; background:rgba(0,0,0,0.45); display:flex; align-items:center; justify-content:center; z-index:9999;">
          <div style="background:#fff; border:2px solid #dc2626; border-radius:10px; max-width:460px; padding:22px; box-shadow:0 10px 25px rgba(0,0,0,0.2);">
            <h2 style="margin-top:0; color:#dc2626;">Gemini AI Unavailable</h2>
            <p style="margin:12px 0; color:#1f2937;">{safe_msg}</p>
            <button class="btn" style="background:#dc2626; border-color:#dc2626;" onclick="document.getElementById('llm-popup').style.display='none'">OK</button>
          </div>
        </div>
        <div class="card" style="border-color:#dc2626; background:#fef2f2; color:#991b1b;">
          <strong>Warning:</strong> {safe_msg}
        </div>
        <script>alert('{js_msg}');</script>
        """

    display_items = human_review[:10]
    if display_items:
        rows_html = []
        for idx, entry in enumerate(display_items):
            disable_accept = "disabled" if entry.new_value == "REVIEW_REQUIRED" else ""
            rows_html.append(
                f"<tr>"
                f"<td>{_esc(entry.row_idx)}</td>"
                f"<td>{_esc(entry.column)}</td>"
                f"<td>{_esc(entry.old_value)}</td>"
                f"<td>{_esc(entry.new_value)}</td>"
                f"<td>{_esc(entry.reason)}</td>"
                f"<td>{entry.confidence:.2f}</td>"
                f"<td>"
                f"<input type='radio' name='dec_{idx}' value='accept' {disable_accept}> Accept &nbsp;"
                f"<input type='radio' name='dec_{idx}' value='reject'> Reject &nbsp;"
                f"<input type='radio' name='dec_{idx}' value='edit'> Edit &nbsp;"
                f"<input type='radio' name='dec_{idx}' value='skip' checked> Skip<br>"
                f"<input type='text' name='edit_val_{idx}' placeholder='Custom value if Edit' style='margin-top:4px; max-width:170px; padding:4px; font-size:12px;'>"
                f"</td>"
                f"</tr>"
            )
        extra_note = (
            f"<p class='muted'>Showing first 10 of {len(human_review)} remaining items.</p>"
            if len(human_review) > 10
            else ""
        )
        review_html = f"""
        <div class="card">
          <h2>Human Review Queue ({len(human_review)} remaining)</h2>
          {extra_note}
          <form action="/session/{session_id}/ai-review" method="post" style="margin-bottom:12px;">
            <button type="submit" class="btn btn-ai">Send Remaining to AI Agent (Gemini)</button>
          </form>
          <form action="/session/{session_id}/review" method="post">
            <div class="scroll-x">
              <table>
                <thead><tr><th>Row</th><th>Column</th><th>Old Value</th><th>Proposed Value</th><th>Reason</th><th>Conf</th><th>Decision</th></tr></thead>
                <tbody>{''.join(rows_html)}</tbody>
              </table>
            </div>
            <div style="margin-top:12px;">
              <button type="submit" class="btn">Apply Human Decisions</button>
            </div>
          </form>
        </div>
        """
    else:
        review_html = """
        <div class="card">
          <h2>Human Review Queue</h2>
          <p class="muted">No ambiguous items remaining for review.</p>
        </div>
        """

    preview_df = corrected_df.head(10)
    cols_html = "".join(f"<th>{_esc(c)}</th>" for c in preview_df.columns)
    data_rows_html = "".join(
        "<tr>" + "".join(f"<td>{_esc(v)}</td>" for v in row) + "</tr>"
        for row in preview_df.itertuples(index=False, name=None)
    )

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Results - {_esc(sess['filename'])}</title>{BASE_STYLE}</head>
<body>
  <div class="topbar">
    <h1>Results: {_esc(sess['filename'])}</h1>
    <div>
      <a href="/" class="btn btn-secondary">Dashboard</a>
      <a href="/logout" class="btn btn-secondary">Logout</a>
    </div>
  </div>
  {popup_html}

  <div class="card">
    <p class="muted">Stored raw file: <code>uploads/{_esc(sess['stored_filename'])}</code></p>
    <div class="stats">
      <div class="stat"><span class="muted">Rows</span><b>{len(sess['raw_df'])} → {len(corrected_df)}</b></div>
      <div class="stat"><span class="muted">Avg Quality</span><b>{sess['avg_before']} → {sess['avg_after']}</b></div>
      <div class="stat"><span class="muted">Issues Detected</span><b>{sess['issues_detected']}</b></div>
      <div class="stat"><span class="muted">Auto-Applied</span><b>{auto_applied}</b></div>
      <div class="stat"><span class="muted">Rejected</span><b>{rejected}</b></div>
      <div class="stat"><span class="muted">Human Review</span><b>{len(human_review)}</b></div>
      <div class="stat"><span class="muted">Time</span><b>{sess['elapsed']}s</b></div>
    </div>
    <div style="margin-top:16px; display:flex; gap:10px; flex-wrap:wrap;">
      <a href="/download/{session_id}/corrected.csv" class="btn">Download Cleaned CSV</a>
      <a href="/download/{session_id}/change_log.csv" class="btn btn-secondary">Download Change Log CSV</a>
    </div>
  </div>

  {review_html}

  <div class="card">
    <h2>Cleaned Data Preview (first 10 rows)</h2>
    <div class="scroll-x">
      <table>
        <thead><tr>{cols_html}</tr></thead>
        <tbody>{data_rows_html}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""


@app.post("/session/{session_id}/review")
async def submit_human_review(session_id: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    sess = SESSIONS.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    if sess["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied.")

    form = await request.form()
    human_review: List[ChangeLogEntry] = sess["human_review"]
    corrected_df: pd.DataFrame = sess["corrected_df"]
    remaining: List[ChangeLogEntry] = []

    for idx, entry in enumerate(human_review):
        decision = form.get(f"dec_{idx}", "skip")
        custom_val = str(form.get(f"edit_val_{idx}", "")).strip()
        if decision == "accept" and entry.new_value != "REVIEW_REQUIRED":
            if entry.row_idx in corrected_df.index and entry.column in corrected_df.columns:
                corrected_df.at[entry.row_idx, entry.column] = entry.new_value
            entry.status = "auto_applied"
            entry.agent = f"{entry.agent}+Human"
            entry.reason = f"{entry.reason} | Approved by human"
        elif decision == "edit" and custom_val != "":
            if entry.row_idx in corrected_df.index and entry.column in corrected_df.columns:
                corrected_df.at[entry.row_idx, entry.column] = custom_val
            entry.new_value = custom_val
            entry.status = "auto_applied"
            entry.agent = f"{entry.agent}+HumanEdit"
            entry.reason = f"{entry.reason} | Edited by human"
        elif decision == "reject":
            entry.status = "rejected"
            entry.agent = f"{entry.agent}+Human"
            entry.reason = f"{entry.reason} | Rejected by human"
        else:
            remaining.append(entry)

    sess["human_review"] = remaining
    verifier = VerifierAgent(use_llm=False)
    sess["avg_after"] = round(float(verifier.score_records(corrected_df, sess["profiles"]).mean()), 4)
    update_uploaded_file_stats(
        session_id,
        sess["avg_after"],
        status="needs_review" if remaining else "completed",
    )
    _save_session_files(session_id, sess)

    return RedirectResponse(url=f"/session/{session_id}", status_code=303)


@app.post("/session/{session_id}/ai-review")
def trigger_ai_review(session_id: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    sess = SESSIONS.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    if sess["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied.")

    human_review: List[ChangeLogEntry] = sess["human_review"]
    if human_review:
        llm = GeminiVerifier()
        if llm.enabled:
            decisions = llm.review_ambiguous_fixes(sess["raw_df"], human_review)
            if llm.last_error:
                sess["llm_warning"] = llm.last_error
            corrected_df: pd.DataFrame = sess["corrected_df"]
            remaining: List[ChangeLogEntry] = []
            for q_idx, entry in enumerate(human_review):
                dec = decisions.get(q_idx)
                if not dec:
                    remaining.append(entry)
                    continue
                action = str(dec.get("decision", "escalate")).lower()
                llm_conf = float(dec.get("confidence", entry.confidence))
                llm_reason = f"{entry.reason} | Gemini: {dec.get('reason', action)}"
                if action == "accept" and llm_conf >= 0.85 and entry.new_value != "REVIEW_REQUIRED":
                    if entry.row_idx in corrected_df.index and entry.column in corrected_df.columns:
                        corrected_df.at[entry.row_idx, entry.column] = entry.new_value
                    entry.status = "auto_applied"
                    entry.agent = f"{entry.agent}+GeminiVerifier"
                    entry.confidence = round(llm_conf, 3)
                    entry.reason = llm_reason
                elif action == "reject":
                    entry.status = "rejected"
                    entry.agent = f"{entry.agent}+GeminiVerifier"
                    entry.confidence = round(llm_conf, 3)
                    entry.reason = llm_reason
                else:
                    entry.reason = llm_reason
                    remaining.append(entry)
            sess["human_review"] = remaining
            verifier = VerifierAgent(use_llm=False)
            sess["avg_after"] = round(float(verifier.score_records(corrected_df, sess["profiles"]).mean()), 4)
            update_uploaded_file_stats(
                session_id,
                sess["avg_after"],
                status="needs_review" if remaining else "completed",
            )
            _save_session_files(session_id, sess)
        else:
            sess["llm_warning"] = "Gemini AI is not configured (missing GEMINI_API_KEY in .env). Please review items manually."

    return RedirectResponse(url=f"/session/{session_id}", status_code=303)


@app.get("/download/{session_id}/{filename}")
def download_file(session_id: str, filename: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    rec = get_file_record(session_id)
    if not rec:
        raise HTTPException(status_code=404, detail="File record not found.")
    if rec["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied.")

    if filename not in {"corrected.csv", "change_log.csv", "human_review.csv"}:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    path = os.path.join(OUTPUT_ROOT, session_id, filename)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(path, media_type="text/csv", filename=filename)
