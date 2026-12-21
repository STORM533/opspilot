from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE model_settings (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            selected text,
            catalog jsonb NOT NULL DEFAULT '{}'::jsonb
        );
        INSERT INTO model_settings DEFAULT VALUES;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE model_settings")
