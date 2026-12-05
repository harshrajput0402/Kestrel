"""Kestrel web server.

Wraps the FinancialResearcher crew in a small HTTP API so a browser can:
  * start a research run for any company,
  * watch the two agents work live (Server-Sent Events),
  * read, copy and download the finished report,
  * reopen earlier reports from disk.

Run locally:   uvicorn financial_researcher.server:app --reload
Demo mode:     KESTREL_DEMO=1 (no API keys needed, simulated agents)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

WEB_DIR = Path(__file__).parent / "web"
DATA_DIR = Path(os.getenv("KESTREL_DATA_DIR", "output")) / "runs"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEMO = os.getenv("KESTREL_DEMO", "").lower() in {"1", "true", "yes"}
MAX_CONCURRENT = int(os.getenv("KESTREL_MAX_CONCURRENT", "2"))
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)

ACTIVE = ("queued", "running")


# --------------------------------------------------------------------------- #
# Run state
# --------------------------------------------------------------------------- #
class Run:
    def __init__(self, company: str, run_id: str | None = None):
        self.id = run_id or uuid.uuid4().hex[:10]
        self.company = company
        self.status = "queued"  # queued | running | done | failed
        self.created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.finished: str | None = None
        self.events: list[dict[str, Any]] = []
        self.report = ""
        self.error = ""
        self.cv = threading.Condition()

    def emit(self, type_: str, **data: Any) -> None:
        with self.cv:
            self.events.append({"i": len(self.events), "t": time.time(), "type": type_, **data})
            self.cv.notify_all()

    def set_status(self, status: str) -> None:
        with self.cv:
            self.status = status
            if status not in ACTIVE:
                self.finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.cv.notify_all()

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "company": self.company,
            "status": self.status,
            "created": self.created,
            "finished": self.finished,
        }

    def full(self) -> dict[str, Any]:
        return {**self.summary(), "report": self.report, "error": self.error, "events": self.events}

    def save(self) -> None:
        (DATA_DIR / f"{self.id}.json").write_text(json.dumps(self.full()), encoding="utf-8")


RUNS: dict[str, Run] = {}


def _load_history() -> None:
    for f in sorted(DATA_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            r = Run(d["company"], d["id"])
            r.status = d["status"] if d["status"] not in ACTIVE else "failed"
            r.created, r.finished = d["created"], d.get("finished")
            r.report, r.error, r.events = d.get("report", ""), d.get("error", ""), d.get("events", [])
            if d["status"] in ACTIVE:
                r.error = "Server restarted before this run finished."
            RUNS[r.id] = r
        except Exception:
            continue


_load_history()


# --------------------------------------------------------------------------- #
# Real crew execution
# --------------------------------------------------------------------------- #
def _tool_query(tool_input: Any) -> str:
    """Pull the human-readable search query out of whatever the agent sent."""
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except Exception:
            return tool_input[:200]
    if isinstance(tool_input, dict):
        for key in ("search_query", "query", "q"):
            if key in tool_input:
                return str(tool_input[key])[:200]
        return json.dumps(tool_input)[:200]
    return str(tool_input)[:200]


def _run_crew(run: Run) -> None:
    from financial_researcher.crew import FinancialResearcher  # heavy import, do it lazily

    stage = {"n": 0}
    names = ["researcher", "analyst"]

    def current() -> str:
        return names[min(stage["n"], 1)]

    def on_step(step: Any) -> None:
        try:
            if hasattr(step, "tool") and getattr(step, "tool", None):
                run.emit(
                    "tool_call",
                    agent=current(),
                    tool=str(step.tool),
                    query=_tool_query(getattr(step, "tool_input", "")),
                )
            elif getattr(step, "thought", None):
                run.emit("thought", agent=current(), text=str(step.thought).strip()[:400])
        except Exception:
            pass

    def on_task(output: Any) -> None:
        done = current()
        stage["n"] += 1
        run.emit("agent_done", agent=done, chars=len(getattr(output, "raw", "") or ""))
        if stage["n"] < 2:
            run.emit("agent_start", agent="analyst")

    crew_obj = FinancialResearcher().crew()
    crew_obj.step_callback = on_step
    crew_obj.task_callback = on_task
    for a in crew_obj.agents:  # some versions only read the agent-level hook
        try:
            a.step_callback = on_step
        except Exception:
            pass

    run.emit("agent_start", agent="researcher")
    result = crew_obj.kickoff(
        inputs={"company": run.company, "current_date": str(datetime.now().date())}
    )
    report = getattr(result, "raw", None) or str(result)
    if not report.strip():
        p = Path("output/report.md")
        report = p.read_text(encoding="utf-8") if p.exists() else ""
    run.report = report


# --------------------------------------------------------------------------- #
# Demo execution (KESTREL_DEMO=1) — lets you preview the UI with no keys
# --------------------------------------------------------------------------- #
def _run_demo(run: Run) -> None:
    c = run.company
    run.emit("agent_start", agent="researcher")
    for q in (f"{c} latest news", f"{c} quarterly earnings revenue", f"{c} risks competitors outlook"):
        time.sleep(1.6)
        run.emit("thought", agent="researcher", text=f"I should look up: {q}")
        time.sleep(0.8)
        run.emit("tool_call", agent="researcher", tool="Search the internet with Serper", query=q)
    time.sleep(1.5)
    run.emit("agent_done", agent="researcher", chars=5400)
    run.emit("agent_start", agent="analyst")
    time.sleep(2.5)
    run.emit("thought", agent="analyst", text="Structuring the findings into an executive summary and outlook.")
    time.sleep(2)
    run.emit("agent_done", agent="analyst", chars=4100)
    run.report = f"""# {c}: Research Report

*Demo output: no live data was fetched. Start the server without `KESTREL_DEMO` to run the real agents.*

## Executive summary

{c} is shown here with placeholder content so you can preview how a finished report reads. A real run replaces every section with sourced, up-to-date findings from the Researcher agent, then adds analysis from the Market Analyst.

## Company status

- Core business and current health
- Leadership and strategy
- Recent filings and announcements

## Historical performance

| Period | Revenue | Note |
|---|---|---|
| Year 1 | 10.0 | Placeholder |
| Year 2 | 12.5 | Placeholder |
| Year 3 | 15.1 | Placeholder |

## Challenges and opportunities

1. Competitive pressure in the core market
2. New product lines
3. Regulatory exposure

## Market outlook

> This report is informational and should not be used for trading decisions.
"""


# --------------------------------------------------------------------------- #
# Worker
# --------------------------------------------------------------------------- #
def _worker(run: Run) -> None:
    with _slots:
        run.set_status("running")
        run.emit("run_start", company=run.company)
        try:
            (_run_demo if DEMO else _run_crew)(run)
            run.set_status("done")
            run.emit("run_done")
        except Exception as e:  # surface the real reason in the UI
            run.error = f"{type(e).__name__}: {e}"
            run.set_status("failed")
            run.emit("run_failed", message=run.error)
        finally:
            run.save()


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
app = FastAPI(title="Kestrel", version="1.0.0")


class StartBody(BaseModel):
    company: str


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "demo": DEMO,
        "auth": AUTH_ON,
        "model": "gemini/gemini-3.5-flash-lite",
        "keys": {
            "gemini": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
            "serper": bool(os.getenv("SERPER_API_KEY")),
        },
    }


@app.post("/api/runs", status_code=201)
def start_run(body: StartBody) -> dict[str, str]:
    company = " ".join(body.company.split())
    if not 2 <= len(company) <= 80:
        raise HTTPException(422, "Company name must be 2 to 80 characters.")
    if not DEMO:
        missing = [k for k, ok in health()["keys"].items() if not ok]
        if missing:
            raise HTTPException(
                400, f"Missing API key: {', '.join(m.upper() for m in missing)}. Add it to your .env file."
            )
    run = Run(company)
    RUNS[run.id] = run
    threading.Thread(target=_worker, args=(run,), daemon=True).start()
    return {"id": run.id}


@app.get("/api/runs")
def list_runs() -> list[dict[str, Any]]:
    return [r.summary() for r in sorted(RUNS.values(), key=lambda r: r.created, reverse=True)]


def _get(run_id: str) -> Run:
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(404, "Run not found.")
    return run


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _get(run_id).full()


@app.delete("/api/runs/{run_id}", status_code=204)
def delete_run(run_id: str) -> None:
    run = _get(run_id)
    if run.status in ACTIVE:
        raise HTTPException(409, "This run is still in progress.")
    RUNS.pop(run_id, None)
    (DATA_DIR / f"{run_id}.json").unlink(missing_ok=True)


@app.get("/api/runs/{run_id}/report.md")
def download_report(run_id: str) -> PlainTextResponse:
    run = _get(run_id)
    if not run.report:
        raise HTTPException(404, "No report yet.")
    slug = "".join(ch if ch.isalnum() else "-" for ch in run.company.lower()).strip("-")
    return PlainTextResponse(
        run.report,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}-report.md"'},
    )


@app.get("/api/runs/{run_id}/stream")
def stream(run_id: str, after: int = Query(0, ge=0)) -> StreamingResponse:
    run = _get(run_id)

    def gen():
        i = after
        while True:
            with run.cv:
                if i >= len(run.events) and run.status in ACTIVE:
                    run.cv.wait(timeout=15)
                batch = run.events[i:]
                active = run.status in ACTIVE
            if batch:
                for e in batch:
                    yield f"data: {json.dumps(e)}\n\n"
                i += len(batch)
            elif active:
                yield ": keep-alive\n\n"
            if not active and i >= len(run.events):
                break

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.exception_handler(Exception)
def _unhandled(_, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)


# --------------------------------------------------------------------------- #
# Login (enabled when KESTREL_PASSWORD is set; mandatory on Render)
# --------------------------------------------------------------------------- #
AUTH_USER = os.getenv("KESTREL_USER", "admin")
AUTH_PASSWORD = os.getenv("KESTREL_PASSWORD", "")
if os.getenv("RENDER") and not AUTH_PASSWORD:
    raise RuntimeError("KESTREL_PASSWORD must be set when deploying on Render.")
AUTH_ON = bool(AUTH_PASSWORD)
_SECRET = (
    os.getenv("KESTREL_SECRET") or hashlib.sha256(f"kestrel:{AUTH_PASSWORD}".encode()).hexdigest()
).encode()
SESSION_SECONDS = int(os.getenv("KESTREL_SESSION_DAYS", "7")) * 86400
COOKIE = "kestrel_session"
PUBLIC = ("/login.html", "/login.css", "/login.js", "/app.css", "/fonts/", "/api/login", "/healthz")
_fails: dict[str, list[float]] = {}


def _sign(msg: str) -> str:
    return hmac.new(_SECRET, msg.encode(), hashlib.sha256).hexdigest()


def _make_token() -> str:
    exp = str(int(time.time()) + SESSION_SECONDS)
    return f"{exp}.{_sign(exp)}"


def _valid(token: str) -> bool:
    try:
        exp, sig = token.split(".")
        return hmac.compare_digest(sig, _sign(exp)) and int(exp) > time.time()
    except Exception:
        return False


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if not AUTH_ON or path.startswith(PUBLIC) or _valid(request.cookies.get(COOKIE, "")):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Sign in required."}, status_code=401)
    return RedirectResponse("/login.html")


class LoginBody(BaseModel):
    username: str
    password: str


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}  # public, for the hosting platform's health check


@app.post("/api/login")
def login(body: LoginBody, request: Request) -> JSONResponse:
    ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
          or (request.client.host if request.client else "?"))
    now = time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < 300]
    if len(recent) >= 5:
        raise HTTPException(429, "Too many attempts. Wait 5 minutes and try again.")
    user_ok = hmac.compare_digest(body.username.encode(), AUTH_USER.encode())
    pass_ok = hmac.compare_digest(body.password.encode(), AUTH_PASSWORD.encode())
    if not (AUTH_ON and user_ok and pass_ok):
        _fails[ip] = recent + [now]
        raise HTTPException(401, "Wrong username or password.")
    _fails.pop(ip, None)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        COOKIE, _make_token(), max_age=SESSION_SECONDS, httponly=True, samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
    )
    return resp


@app.post("/api/logout")
def logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def main() -> None:
    import uvicorn

    uvicorn.run(
        "financial_researcher.server:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
    )


if __name__ == "__main__":
    main()
