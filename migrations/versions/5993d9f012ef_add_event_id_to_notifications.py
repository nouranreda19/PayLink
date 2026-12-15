
"""add event id to notifications

Revision ID: 5993d9f012ef
Revises: a788dfe2fc61
Create Date: 2026-12-15 19:50:11.316699

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "5993d9f012ef"
down_revision: Union[str, Sequence[str], None] = "a788dfe2fc61"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add event_id as nullable to support existing records.
    op.add_column(
        "notifications",
        sa.Column("event_id", sa.String(length=36), nullable=True),
    )

    # 2. Give every existing notification its own event ID.
    op.execute(
        """
        UPDATE notifications
        SET event_id = CONVERT(VARCHAR(36), NEWID())
        WHERE event_id IS NULL
        """
    )

    # 3. Make event_id mandatory.
    op.alter_column(
        "notifications",
        "event_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    # 4. Prevent duplicate notifications for the same event and channel.
    op.create_unique_constraint(
        "uq_notifications_event_channel",
        "notifications",
        ["event_id", "channel"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_notifications_event_channel",
        "notifications",
        type_="unique",
    )

    op.drop_column("notifications", "event_id")
