from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE incidents (
            id uuid PRIMARY KEY,
            fingerprint text NOT NULL,
            started_at timestamptz NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now(),
            resolved_at timestamptz,
            labels jsonb NOT NULL,
            annotations jsonb NOT NULL,
            UNIQUE (fingerprint, started_at)
        );
        CREATE INDEX incidents_received ON incidents (received_at DESC);
        CREATE TABLE runs (
            id uuid PRIMARY KEY REFERENCES incidents ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'complete', 'escalated')),
            lease_token uuid,
            lease_expires_at timestamptz,
            attempts integer NOT NULL DEFAULT 0,
            finished_at timestamptz,
            provider text,
            model text,
            steps integer,
            tokens integer,
            cost_usd numeric(12, 8),
            report jsonb,
            trace jsonb NOT NULL DEFAULT '[]'
        );
        CREATE TABLE outbox (
            run_id uuid PRIMARY KEY REFERENCES runs ON DELETE CASCADE,
            next_attempt_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE feedback (
            id uuid PRIMARY KEY,
            run_id uuid NOT NULL REFERENCES runs ON DELETE CASCADE,
            verdict text NOT NULL CHECK (verdict IN ('correct', 'wrong', 'partial')),
            note text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE worker_heartbeat (
            id boolean PRIMARY KEY DEFAULT true CHECK (id),
            seen_at timestamptz NOT NULL
        );
        CREATE TABLE llm_budget (
            day date PRIMARY KEY,
            reserved_usd numeric(12, 8) NOT NULL
        );
        CREATE TABLE runbooks (
            key text PRIMARY KEY,
            title text NOT NULL,
            content text NOT NULL,
            document tsvector GENERATED ALWAYS AS (
                to_tsvector('english', title || ' ' || content)
            ) STORED
        );
        CREATE INDEX runbooks_document ON runbooks USING GIN (document);
        INSERT INTO runbooks (key, title, content) VALUES
            ('redis', 'Redis reachability', 'Check Redis availability and API readiness.'),
            ('mongo', 'MongoDB reachability', 'Check Mongo metrics and replica health.'),
            ('scrape', 'Missing API replica', 'Compare scrape targets and deployment status.'),
            ('http', 'HTTP 5xx errors', 'Review request status codes and recent deployments.'),
            ('latency', 'Slow message delivery', 'Check p95 delivery and resource usage.'),
            ('socket', 'WebSocket drop', 'Compare connection count and replica health.'),
            ('quiet', 'Quiet demo window', 'Confirm the expected traffic window.'),
            ('ratelimit', 'Rate-limit burst', 'Inspect affected quotas and traffic volume.'),
            ('auth', 'Authentication failures', 'Review aggregate authentication outcomes.'),
            ('unknown', 'Escalation', 'Record the evidence gaps and request operator review.');
    """)


def downgrade() -> None:
    op.execute(
        "DROP TABLE runbooks, llm_budget, worker_heartbeat, feedback, outbox, runs, incidents"
    )
