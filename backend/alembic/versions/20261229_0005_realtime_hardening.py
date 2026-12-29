"""realtime hardening: single-use WebSocket tickets and cross-process event notification

Adds ws_ticket_uses (one row per consumed ticket jti) and an AFTER INSERT trigger on
auction_events that calls pg_notify('auction_events', auction_id). Notifications are delivered
only on commit. No existing table or row changes. Fully reversible.

Revision ID: 0005_realtime_hardening
Revises: 0004_multi_season
Create Date: 2026-12-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_realtime_hardening"
down_revision: str | None = "0004_multi_season"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ws_ticket_uses",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("auction_id", sa.UUID(), nullable=False),
        sa.Column(
            "used_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["auction_id"],
            ["auctions.id"],
            name=op.f("fk_ws_ticket_uses_auction_id_auctions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ws_ticket_uses_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("jti", name=op.f("pk_ws_ticket_uses")),
    )
    op.create_index("ix_ws_ticket_uses_expires_at", "ws_ticket_uses", ["expires_at"])
    op.execute(
        """
        CREATE FUNCTION auction_events_notify() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_notify('auction_events', NEW.auction_id::text);
            RETURN NULL;
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER auction_events_notify AFTER INSERT ON auction_events "
        "FOR EACH ROW EXECUTE FUNCTION auction_events_notify()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER auction_events_notify ON auction_events")
    op.execute("DROP FUNCTION auction_events_notify()")
    op.drop_index("ix_ws_ticket_uses_expires_at", table_name="ws_ticket_uses")
    op.drop_table("ws_ticket_uses")
