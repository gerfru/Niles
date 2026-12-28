"""Scope event identity to the source and retire obsolete empty-page vectors."""

from alembic import op

revision = "017"
down_revision = "016"


def upgrade() -> None:
    op.execute("""
        CREATE UNIQUE INDEX events_source_uid ON events (source_id, caldav_uid)
        NULLS NOT DISTINCT WHERE caldav_uid IS NOT NULL
    """)
    op.drop_constraint("events_caldav_uid_key", "events", type_="unique")
    op.execute("""
        DELETE FROM notion_embeddings e USING notion_pages p
        WHERE e.page_id = p.id AND p.content_text = ''
    """)


def downgrade() -> None:
    # Restore global uniqueness first: conflicting calendars must abort the downgrade.
    op.create_unique_constraint("events_caldav_uid_key", "events", ["caldav_uid"])
    op.drop_index("events_source_uid", table_name="events")
