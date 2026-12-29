"""Disposable vectors scoped to one personal Outline connection."""

from alembic import op

revision = "019"
down_revision = "018"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE outline_connections
        ADD COLUMN connection_id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
        ADD COLUMN indexed_at timestamptz
    """)
    op.execute("""
        CREATE TABLE outline_chunks (
            connection_id uuid NOT NULL REFERENCES outline_connections(connection_id) ON DELETE CASCADE,
            document_id uuid NOT NULL,
            revision integer NOT NULL,
            digest bytea NOT NULL,
            embedding vector(768) NOT NULL,
            PRIMARY KEY (connection_id, document_id, digest)
        )
    """)


def downgrade() -> None:
    op.drop_table("outline_chunks")
    op.drop_column("outline_connections", "indexed_at")
    op.drop_column("outline_connections", "connection_id")
