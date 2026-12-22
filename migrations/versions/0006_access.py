from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE api_limits (
            scope text NOT NULL,
            client text NOT NULL,
            window_start timestamptz NOT NULL,
            hits integer NOT NULL,
            PRIMARY KEY (scope, client)
        );
        CREATE INDEX api_limits_expiry ON api_limits(window_start);
        CREATE TABLE operator_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            actor text NOT NULL,
            action text NOT NULL,
            target text,
            status integer NOT NULL
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE operator_events, api_limits")
