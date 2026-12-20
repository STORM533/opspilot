from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("ALTER TABLE feedback ADD COLUMN expected_cause text")


def downgrade() -> None:
    op.execute("ALTER TABLE feedback DROP COLUMN expected_cause")
