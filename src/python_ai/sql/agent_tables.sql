-- Tables for the approval flow: the proposals waiting for a person, and the
-- audit log of every decision about them.
--
-- Safe to run more than once. The migrate command runs it only when one of the
-- tables is missing. "user" is a reserved word in Postgres, so it is quoted.
-- Keep the status and decision lists in step with ProposalStatus in schemas.py
-- and AuditDecision in audit.py.

-- One row per proposal. proposal holds the checked draft (action, repo, title,
-- body, rationale). The issue columns are filled once the issue exists, and
-- error holds the fixed message of the last failed attempt.
CREATE TABLE IF NOT EXISTS proposals (
    id text PRIMARY KEY,
    "user" text NOT NULL,
    proposal jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'failed')),
    issue_url text,
    issue_number integer,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS proposals_user_created_idx ON proposals ("user", created_at);

-- One row per decision. Rows are only ever added, never changed or removed.
-- proposal is the proposal as it was then, with its id; result is the issue
-- that was created; error is the fixed message that was shown.
CREATE TABLE IF NOT EXISTS audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts timestamptz NOT NULL DEFAULT now(),
    "user" text NOT NULL,
    proposal jsonb,
    decision text NOT NULL
        CHECK (decision IN ('proposed', 'executed', 'rejected', 'failed', 'refused')),
    result jsonb,
    error text
);

CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log ("user", id);
