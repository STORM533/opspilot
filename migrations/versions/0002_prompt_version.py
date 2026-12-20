from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("ALTER TABLE runs ADD COLUMN prompt_version text")


def downgrade() -> None:
    op.execute("ALTER TABLE runs DROP COLUMN prompt_version")
