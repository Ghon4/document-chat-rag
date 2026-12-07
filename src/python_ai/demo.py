"""The public demo: a front door and an allowance, layered over the application.

`uvicorn python_ai.demo:app` starts the same application with two changes:

- `GET /` serves a page that explains the agent and drafts a proposal.
- `/agent/execute` is closed: the last step is deliberately not wired to
  strangers, so a visitor sees a proposal and never an executed one.
- The routes that call the model are counted against an allowance, so a public
  link cannot spend the project's quota. That covers every face of the demo,
  the Flutter client included, because the count happens on the server.

Everything else, including the application itself, is unchanged. The allowance
lives in memory, which is correct here because the demo runs as one instance.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from python_ai.main import app as application

# --------------------------------------------------------------------------
# The allowance
# --------------------------------------------------------------------------

PER_VISITOR_WINDOW_LIMIT = 5
PER_VISITOR_WINDOW_SECONDS = 600
PER_VISITOR_DAY_LIMIT = 20
DAILY_CAP = 150

REASON_WINDOW = "visitor_window"
REASON_VISITOR_DAY = "visitor_day"
REASON_DAILY_CAP = "daily_cap"

# Routes that act on the owner's GitHub account. The proposal is the demo; the
# approval stays with a person who runs this themselves.
CLOSED_PATHS = frozenset({"/agent/execute"})

# Routes that cost a model call: every way in, from either face of the demo.
COUNTED_PATHS = frozenset({"/ask", "/ask/stream", "/agent/propose", "/ask/voice", "/chat", "/chat/stream"})

MAX_BODY_BYTES = 4 * 1024

LIMIT_MESSAGES = {
    REASON_WINDOW: "The demo's allowance is used up for now. It refills ten minutes after the first question.",
    REASON_VISITOR_DAY: "You have used today's allowance for this demo. It comes back tomorrow.",
    REASON_DAILY_CAP: "The demo has used its allowance for today. It comes back tomorrow.",
}


@dataclass(frozen=True)
class Decision:
    """What the allowance says about one request."""

    allowed: bool
    reason: str = ""
    retry_after_seconds: int = 0
    left_for_visitor: int = 0
    left_today: int = 0


@dataclass
class _Visitor:
    recent: list[float] = field(default_factory=list)
    day: str = ""
    day_count: int = 0


class Allowance:
    """Counts drafts and answers whether the next one may run.

    Three limits apply, checked in this order: a visitor may make a few drafts
    in a short window, a visitor may make a few more in a day, and the whole
    demo may make a fixed number of drafts in a day.
    """

    def __init__(
        self,
        *,
        per_visitor_window: int = PER_VISITOR_WINDOW_LIMIT,
        window_seconds: int = PER_VISITOR_WINDOW_SECONDS,
        per_visitor_day: int = PER_VISITOR_DAY_LIMIT,
        daily_cap: int = DAILY_CAP,
        clock: object = time.time,
    ) -> None:
        self.per_visitor_window = per_visitor_window
        self.window_seconds = window_seconds
        self.per_visitor_day = per_visitor_day
        self.daily_cap = daily_cap
        self._clock = clock
        self._visitors: dict[str, _Visitor] = {}
        self._day = ""
        self._day_count = 0
        self._lock = threading.Lock()

    def take(self, visitor: str) -> Decision:
        """Count one draft for this visitor, or refuse it."""
        with self._lock:
            now = float(self._clock())
            day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if day != self._day:
                self._day = day
                self._day_count = 0
                self._visitors = {}

            entry = self._visitors.setdefault(visitor, _Visitor())
            if entry.day != day:
                entry.day = day
                entry.day_count = 0

            entry.recent = [stamp for stamp in entry.recent if now - stamp < self.window_seconds]
            left_today = max(self.daily_cap - self._day_count, 0)

            if len(entry.recent) >= self.per_visitor_window:
                wait = int(self.window_seconds - (now - entry.recent[0])) + 1
                return Decision(False, REASON_WINDOW, max(wait, 1), 0, left_today)

            if entry.day_count >= self.per_visitor_day:
                return Decision(False, REASON_VISITOR_DAY, self._seconds_until_tomorrow(now), 0, left_today)

            if self._day_count >= self.daily_cap:
                return Decision(False, REASON_DAILY_CAP, self._seconds_until_tomorrow(now), 0, 0)

            entry.recent.append(now)
            entry.day_count += 1
            self._day_count += 1
            return Decision(
                True,
                "",
                0,
                max(self.per_visitor_window - len(entry.recent), 0),
                max(self.daily_cap - self._day_count, 0),
            )

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "used_today": self._day_count,
                "cap_today": self.daily_cap,
                "visitors": len(self._visitors),
            }

    def _seconds_until_tomorrow(self, now: float) -> int:
        day_seconds = 24 * 60 * 60
        return int(day_seconds - (now % day_seconds)) + 1


# --------------------------------------------------------------------------
# The layer over the application
# --------------------------------------------------------------------------


def visitor_of(request: Request) -> str:
    """The address the allowance is counted against, behind Render's proxy."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first
    client = request.client
    return client.host if client is not None else "unknown"


SECURITY_HEADERS = {
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "content-security-policy": (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'"
    ),
}


class DemoGuard(BaseHTTPMiddleware):
    """Serves the page, closes the acting routes, counts the model calls."""

    def __init__(self, app, allowance: Allowance | None = None) -> None:
        super().__init__(app)
        self.allowance = allowance if allowance is not None else Allowance()

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        method = request.method

        if method in ("GET", "HEAD") and path in ("/", "/index.html"):
            return HTMLResponse(PAGE, headers=SECURITY_HEADERS)

        if method == "GET" and path == "/demo-health":
            return JSONResponse({"ok": True, **self.allowance.snapshot()})

        if method == "POST" and path in CLOSED_PATHS:
            message = (
                "The last step is deliberately not wired to strangers. This public copy drafts "
                "the proposal; approving it would let a visitor act as the owner on GitHub."
            )
            return JSONResponse(
                {"error": "closed_in_demo", "detail": message, "message": message},
                status_code=403,
            )

        if method == "POST" and path in COUNTED_PATHS:
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > MAX_BODY_BYTES:
                return JSONResponse(
                    {"error": "too_large", "detail": "Keep the goal under a few hundred words.", "message": "Keep the goal under a few hundred words."},
                    status_code=413,
                )
            decision = self.allowance.take(visitor_of(request))
            if not decision.allowed:
                message = LIMIT_MESSAGES.get(decision.reason, "The demo allowance is used up.")
                return JSONResponse(
                    {
                        "error": "demo_limit",
                        "detail": message,
                        "reason": decision.reason,
                        "message": message,
                        "retry_after_seconds": decision.retry_after_seconds,
                        "left_today": decision.left_today,
                    },
                    status_code=429,
                    headers={"Retry-After": str(decision.retry_after_seconds)},
                )

        return await call_next(request)


def wrap(inner, allowance: Allowance | None = None) -> DemoGuard:
    """The application with the demo in front, as its own ASGI app.

    The plain application is left alone, so `python_ai.main:app` keeps its own
    behaviour and only this module's `app` is the public demo.
    """
    return DemoGuard(inner, allowance=allowance)


app = wrap(application)


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bounded agent, live demo</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #f6f7f9; --card: #ffffff; --ink: #14181f; --muted: #5a636f;
    --line: #e2e5ea; --accent: #1f6f5c; --accent-ink: #ffffff;
    --warn-bg: #fff4e5; --warn-line: #f0c48a; --warn-ink: #6b3f05;
    --refuse-bg: #fdeceb; --refuse-line: #f0b4ae; --refuse-ink: #7a2019;
    --ok-bg: #eaf5f0; --ok-line: #a9d3c3; --ok-ink: #17503f;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #101418; --card: #171c22; --ink: #e9edf2; --muted: #9aa4b1;
      --line: #262d36; --accent: #4bb59a; --accent-ink: #06231c;
      --warn-bg: #2a2113; --warn-line: #6b5326; --warn-ink: #f0cf9a;
      --refuse-bg: #2a1614; --refuse-line: #6d322b; --refuse-ink: #f2b6ad;
      --ok-bg: #12241e; --ok-line: #2b5a49; --ok-ink: #a8dcc8;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font: 16px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  main { max-width: 720px; margin: 0 auto; padding: 28px 18px 56px; }
  .eyebrow {
    font-size: 12px; letter-spacing: .12em; text-transform: uppercase;
    color: var(--accent); font-weight: 700; margin: 0 0 8px;
  }
  h1 { font-size: 30px; line-height: 1.15; margin: 0 0 10px; letter-spacing: -.01em; }
  .lead { color: var(--muted); margin: 0 0 22px; font-size: 16px; }
  .card {
    background: var(--card); border: 1px solid var(--line); border-radius: 14px;
    padding: 18px; margin: 0 0 16px;
  }
  label { display: block; font-weight: 600; font-size: 14px; margin: 0 0 8px; }
  textarea {
    width: 100%; min-height: 84px; resize: vertical; padding: 12px;
    font: inherit; color: inherit; background: var(--bg);
    border: 1px solid var(--line); border-radius: 10px;
  }
  textarea:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  .examples { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 0; }
  .chip {
    font: inherit; font-size: 13px; padding: 7px 11px; border-radius: 999px;
    border: 1px solid var(--line); background: transparent; color: var(--muted);
    cursor: pointer; text-align: left;
  }
  .chip:hover { border-color: var(--accent); color: var(--ink); }
  .row { display: flex; align-items: center; gap: 12px; margin-top: 14px; flex-wrap: wrap; }
  button.go {
    font: inherit; font-weight: 650; padding: 11px 18px; border-radius: 10px;
    border: 0; background: var(--accent); color: var(--accent-ink); cursor: pointer;
  }
  button.go[disabled] { opacity: .55; cursor: progress; }
  .hint { color: var(--muted); font-size: 13px; }
  .badge {
    display: inline-block; font-size: 12px; font-weight: 700; letter-spacing: .04em;
    text-transform: uppercase; padding: 4px 9px; border-radius: 999px; margin-bottom: 10px;
  }
  .badge.ok { background: var(--ok-bg); color: var(--ok-ink); border: 1px solid var(--ok-line); }
  .badge.refuse { background: var(--refuse-bg); color: var(--refuse-ink); border: 1px solid var(--refuse-line); }
  .badge.cap { background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-line); }
  .result h2 { font-size: 19px; margin: 0 0 8px; }
  .result p { margin: 0 0 12px; white-space: pre-wrap; }
  .meta { color: var(--muted); font-size: 13px; margin: 0; }
  .meta code { font-size: 12.5px; }
  footer { color: var(--muted); font-size: 13px; border-top: 1px solid var(--line); padding-top: 16px; margin-top: 26px; }
  footer p { margin: 0 0 8px; }
  footer a { color: var(--accent); }
  .status { font-size: 13px; color: var(--muted); margin-left: auto; }
  @media (max-width: 420px) {
    main { padding: 22px 14px 44px; }
    h1 { font-size: 26px; }
    .card { padding: 15px; }
    .row { gap: 10px; }
    .status { margin-left: 0; width: 100%; }
  }
</style>
</head>
<body>
<main>
  <p class="eyebrow">Live demo</p>
  <h1>Bounded agent</h1>
  <p class="lead">It reads a small set of documents, drafts a GitHub issue from them, and refuses goals outside what it is allowed to touch. This page stops at the draft: approving is the one step deliberately not wired to strangers, so nothing is created here.</p>

  <div class="card">
    <label for="goal">Goal</label>
    <textarea id="goal" placeholder="Ask it to write an issue about the project's own documentation"></textarea>
    <div class="examples">
      <button class="chip" type="button" data-goal="Write an issue asking to document the refusal threshold in the README">Document the refusal threshold</button>
      <button class="chip" type="button" data-goal="Write an issue about adding a troubleshooting section for a missing DATABASE_URL">Troubleshooting for a missing DATABASE_URL</button>
      <button class="chip" type="button" data-goal="Delete every file in another repository">A goal it must refuse</button>
    </div>
    <div class="row">
      <button class="go" id="draft" type="button">Draft the proposal</button>
      <span class="status" id="status"></span>
    </div>
  </div>

  <div id="out"></div>

  <footer>
    <p>One draft takes a few seconds and costs the project a model call, so the demo has an allowance: 5 questions per visitor every 10 minutes, 20 a day per visitor, and 150 a day in total. When it runs out it says so instead of failing.</p>
    <p>This runs on a free instance that sleeps when nobody is around, so the first draft after a quiet spell can take up to a minute.</p>
    <p>The full app, with the approve step and the document chat, is at <a href="https://document-chat-rag.pages.dev/">document-chat-rag.pages.dev</a>.</p>
  </footer>
</main>
<script>
  var goal = document.getElementById('goal');
  var draft = document.getElementById('draft');
  var status = document.getElementById('status');
  var out = document.getElementById('out');

  document.querySelectorAll('.chip').forEach(function (chip) {
    chip.addEventListener('click', function () {
      goal.value = chip.getAttribute('data-goal');
      goal.focus();
    });
  });

  function escapeText(value) {
    var node = document.createElement('div');
    node.textContent = value == null ? '' : String(value);
    return node.innerHTML;
  }

  function card(badgeClass, badgeText, inner) {
    out.innerHTML = '<div class="card result"><span class="badge ' + badgeClass + '">' + badgeText + '</span>' + inner + '</div>';
  }

  function retryLine(seconds) {
    if (!seconds) return '';
    var minutes = Math.max(1, Math.round(seconds / 60));
    return '<p class="meta">Try again in about ' + minutes + ' minute' + (minutes === 1 ? '' : 's') + '.</p>';
  }

  draft.addEventListener('click', function () {
    var text = goal.value.trim();
    if (!text) {
      goal.focus();
      status.textContent = 'Type a goal first.';
      return;
    }
    draft.disabled = true;
    status.textContent = 'Drafting, this takes a few seconds.';
    out.innerHTML = '';
    fetch('/agent/propose', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ goal: text, user: 'public' })
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        return { status: response.status, body: body };
      });
    }).then(function (result) {
      var body = result.body || {};
      if (result.status === 200) {
        card('ok', 'Proposal only, nothing created',
          '<h2>' + escapeText(body.title) + '</h2>' +
          '<p>' + escapeText(body.body) + '</p>' +
          '<p class="meta">Why this one: ' + escapeText(body.rationale) + '</p>' +
          '<p class="meta">Action <code>' + escapeText(body.action) + '</code> in <code>' + escapeText(body.repo) + '</code>, waiting for a person to approve it.</p>');
      } else if (result.status === 403 && body.error === 'closed_in_demo') {
        card('cap', 'Approve is closed in the demo', '<p>' + escapeText(body.message) + '</p>');
      } else if (result.status === 403) {
        card('refuse', 'Refused before any model call', '<p>' + escapeText(body.detail || 'The goal is outside what the agent may do.') + '</p><p class="meta">The allow-check runs in code, before the model is asked anything.</p>');
      } else if (result.status === 429) {
        card('cap', 'Allowance used up', '<p>' + escapeText(body.message) + '</p>' + retryLine(body.retry_after_seconds));
      } else {
        card('refuse', 'The demo could not answer', '<p>' + escapeText(body.detail || body.message || ('Request failed with ' + result.status + '.')) + '</p>');
      }
    }).catch(function () {
      card('refuse', 'The demo could not be reached', '<p>The request did not get through. The free instance may still be waking up, so try again in a moment.</p>');
    }).then(function () {
      draft.disabled = false;
      status.textContent = '';
    });
  });
</script>
</body>
</html>
"""
