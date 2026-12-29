"""Personal, origin-bound Outline connections."""

from alembic import op

revision = "018"
down_revision = "017"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE outline_connections (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            origin TEXT NOT NULL,
            workspace_id UUID NOT NULL,
            account_id UUID NOT NULL,
            ciphertext TEXT NOT NULL
        )
    """)


def downgrade() -> None:
    op.drop_table("outline_connections")
