from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE dead_letters (
            id uuid PRIMARY KEY,
            run_id uuid NOT NULL REFERENCES runs ON DELETE CASCADE,
            attempts integer NOT NULL CHECK (attempts > 0),
            reason text NOT NULL,
            failed_at timestamptz NOT NULL DEFAULT now(),
            retried_at timestamptz
        );
        CREATE UNIQUE INDEX dead_letters_open ON dead_letters(run_id)
            WHERE retried_at IS NULL;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE dead_letters")
