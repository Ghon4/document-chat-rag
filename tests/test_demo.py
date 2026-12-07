"""The public demo: the allowance, the closed routes, the page."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_ai.demo import (
    DAILY_CAP,
    PER_VISITOR_DAY_LIMIT,
    PER_VISITOR_WINDOW_LIMIT,
    REASON_DAILY_CAP,
    REASON_VISITOR_DAY,
    REASON_WINDOW,
    Allowance,
    DemoGuard,
    visitor_of,
)

PROPOSAL = {
    "action": "create_github_issue",
    "repo": "Ghon4/document-chat-rag",
    "title": "Document the refusal threshold",
    "body": "The README does not say where the gate refuses.",
    "rationale": "The goal asks for the threshold to be documented.",
    "id": "prop-1",
    "status": "pending",
    "trace": [],
}

START = 1_000_000.0


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, now: float = START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def build(allowance: Allowance | None = None) -> tuple[TestClient, list[str]]:
    """A stand-in application behind the demo layer, so no model is called."""
    app = FastAPI()
    called: list[str] = []

    @app.post("/agent/propose")
    def propose() -> dict[str, object]:
        called.append("propose")
        return PROPOSAL

    @app.post("/ask")
    def ask() -> dict[str, str]:
        called.append("ask")
        return {"answer": "grounded"}

    @app.post("/chat")
    def chat() -> dict[str, str]:
        called.append("chat")
        return {"answer": "grounded"}

    app.add_middleware(DemoGuard, allowance=allowance)
    return TestClient(app), called


def test_a_visitor_gets_the_window_allowance_then_is_told_to_wait() -> None:
    allowance = Allowance(clock=Clock())

    for _ in range(PER_VISITOR_WINDOW_LIMIT):
        assert allowance.take("203.0.113.9").allowed

    refused = allowance.take("203.0.113.9")
    assert refused.allowed is False
    assert refused.reason == REASON_WINDOW
    assert refused.retry_after_seconds > 0


def test_the_window_refills_after_it_passes() -> None:
    clock = Clock()
    allowance = Allowance(clock=clock)
    for _ in range(PER_VISITOR_WINDOW_LIMIT):
        allowance.take("203.0.113.9")

    clock.advance(601)

    assert allowance.take("203.0.113.9").allowed


def test_one_visitor_does_not_spend_another_visitor_allowance() -> None:
    allowance = Allowance(clock=Clock())
    for _ in range(PER_VISITOR_WINDOW_LIMIT):
        allowance.take("203.0.113.9")

    assert allowance.take("198.51.100.4").allowed


def test_a_visitor_is_stopped_at_the_daily_limit_even_with_time_between() -> None:
    clock = Clock()
    allowance = Allowance(clock=clock)
    for _ in range(PER_VISITOR_DAY_LIMIT):
        assert allowance.take("203.0.113.9").allowed
        clock.advance(601)

    refused = allowance.take("203.0.113.9")

    assert refused.allowed is False
    assert refused.reason == REASON_VISITOR_DAY


def test_the_whole_demo_stops_at_the_daily_cap() -> None:
    allowance = Allowance(clock=Clock(), daily_cap=2)
    assert allowance.take("203.0.113.9").allowed
    assert allowance.take("198.51.100.4").allowed

    refused = allowance.take("192.0.2.7")

    assert refused.allowed is False
    assert refused.reason == REASON_DAILY_CAP
    assert refused.retry_after_seconds > 0


def test_the_cap_starts_again_on_the_next_day() -> None:
    clock = Clock()
    allowance = Allowance(clock=clock, daily_cap=1)
    assert allowance.take("203.0.113.9").allowed
    assert allowance.take("203.0.113.9").allowed is False

    clock.advance(24 * 60 * 60)

    assert allowance.take("203.0.113.9").allowed


def test_the_snapshot_counts_what_was_used() -> None:
    allowance = Allowance(clock=Clock())
    allowance.take("203.0.113.9")
    allowance.take("198.51.100.4")

    snapshot = allowance.snapshot()

    assert snapshot["used_today"] == 2
    assert snapshot["cap_today"] == DAILY_CAP
    assert snapshot["visitors"] == 2


def test_the_root_serves_a_page_that_explains_the_demo() -> None:
    client, _ = build()

    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Bounded agent" in response.text
    assert "/agent/propose" in response.text


def test_a_proposal_passes_through_until_the_allowance_runs_out() -> None:
    client, called = build(Allowance(clock=Clock()))

    for _ in range(PER_VISITOR_WINDOW_LIMIT):
        assert client.post("/agent/propose", json={"goal": "write an issue"}).status_code == 200

    refused = client.post("/agent/propose", json={"goal": "write an issue"})

    assert refused.status_code == 429
    assert refused.json()["error"] == "demo_limit"
    assert refused.json()["message"]
    assert refused.json()["detail"] == refused.json()["message"]
    assert int(refused.headers["retry-after"]) > 0
    assert len(called) == PER_VISITOR_WINDOW_LIMIT


def test_the_daily_cap_refuses_everyone_and_says_so() -> None:
    client, called = build(Allowance(clock=Clock(), per_visitor_window=5, per_visitor_day=5, daily_cap=1))
    assert client.post("/agent/propose", json={"goal": "one"}).status_code == 200

    refused = client.post("/agent/propose", json={"goal": "two"}, headers={"x-forwarded-for": "198.51.100.4"})

    assert refused.status_code == 429
    assert refused.json()["reason"] == REASON_DAILY_CAP
    assert called == ["propose"]


def test_approving_is_closed_to_strangers() -> None:
    client, called = build()

    response = client.post("/agent/execute", json={"id": "prop-1", "user": "public"})

    assert response.status_code == 403
    assert response.json()["error"] == "closed_in_demo"
    assert response.json()["message"]
    assert called == []


def test_every_face_of_the_demo_is_counted() -> None:
    client, called = build(Allowance(clock=Clock(), per_visitor_window=1))

    assert client.post("/ask", json={"question": "one"}).status_code == 200
    assert client.post("/chat", json={"question": "two"}).status_code == 429
    assert called == ["ask"]


def test_a_route_outside_the_counted_set_is_untouched() -> None:
    client, called = build(Allowance(clock=Clock(), per_visitor_window=1, daily_cap=1))
    client.post("/ask", json={"question": "one"})

    assert client.get("/demo-health").status_code == 200
    assert called == ["ask"]


def test_a_goal_over_the_size_limit_is_refused_before_counting() -> None:
    client, called = build(Allowance(clock=Clock()))

    response = client.post("/agent/propose", json={"goal": "x" * 5000})

    assert response.status_code == 413
    assert called == []
    assert client.get("/demo-health").json()["used_today"] == 0


def test_health_reports_the_allowance_without_spending_it() -> None:
    client, _ = build(Allowance(clock=Clock(), daily_cap=150))

    body = client.get("/demo-health").json()

    assert body["ok"] is True
    assert body["cap_today"] == 150
    assert body["used_today"] == 0


def test_visitors_are_counted_apart() -> None:
    client, _ = build(Allowance(clock=Clock(), per_visitor_window=1))
    first_visitor = {"x-forwarded-for": "203.0.113.9, 10.0.0.1"}

    first = client.post("/agent/propose", json={"goal": "a"}, headers=first_visitor)
    same = client.post("/agent/propose", json={"goal": "b"}, headers=first_visitor)
    other = client.post("/agent/propose", json={"goal": "c"}, headers={"x-forwarded-for": "198.51.100.4"})

    assert first.status_code == 200
    assert same.status_code == 429
    assert other.status_code == 200


def test_the_visitor_comes_from_the_forwarded_header_behind_a_proxy() -> None:
    client, _ = build()

    request = client.build_request("POST", "/agent/propose", headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1"})

    assert visitor_of(request) == "203.0.113.9"


def test_the_demo_entry_point_wraps_the_real_application() -> None:
    from python_ai.demo import app
    from python_ai.main import app as plain

    assert app is not plain
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/demo-health").json()["ok"] is True


def test_the_plain_application_keeps_its_own_behaviour() -> None:
    from python_ai.main import app as plain

    client = TestClient(plain)

    root = client.get("/", follow_redirects=False)
    assert root.status_code == 307
    assert root.headers["location"] == "/docs"
