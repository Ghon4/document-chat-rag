"""Run the agent over a list of goals and fail if any run does not finish.

This is the check that came out of a trace: two runs in twenty-one answered 502
because the model's reply could not be read, and nothing retried. The agent now
retries once, so the same goals should all come back with a proposal. If one
comes back 502 again, this script exits non-zero.

It talks to the real model and the real database, so it is not part of the
offline test suite. Run it with the same .env the API uses:

    python scripts/agent_regression.py
    python scripts/agent_regression.py --goals evals/agent_goals.txt --limit 20
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from python_ai.settings import load_env_file  # noqa: E402

load_env_file(ROOT / ".env")

from fastapi.testclient import TestClient  # noqa: E402

from python_ai.main import app  # noqa: E402

DEFAULT_GOALS = ROOT / "evals" / "agent_goals.txt"
BAD_STATUS = 502


def read_goals(path: Path, limit: int | None) -> list[str]:
    goals = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return goals[:limit] if limit else goals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goals", type=Path, default=DEFAULT_GOALS)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--user", default="public")
    args = parser.parse_args()

    goals = read_goals(args.goals, args.limit)
    client = TestClient(app)
    failures = 0
    started = time.monotonic()
    for number, goal in enumerate(goals, start=1):
        response = client.post("/agent/propose", json={"goal": goal, "user": args.user})
        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        detail = body.get("detail") or ""
        bad = response.status_code == BAD_STATUS
        failures += 1 if bad else 0
        print(
            f"{number:2d}/{len(goals)} {response.status_code} "
            f"{'FAIL ' if bad else 'ok   '} {goal[:60]}{(' - ' + detail) if detail else ''}",
            flush=True,
        )
    took = time.monotonic() - started
    print(f"\n{len(goals)} goals in {took:.1f}s, {failures} returned {BAD_STATUS}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
