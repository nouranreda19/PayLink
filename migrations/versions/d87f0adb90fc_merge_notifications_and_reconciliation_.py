"""merge notifications and reconciliation migrations

Revision ID: d87f0adb90fc
Revises: 5993d9f012ef, d1d004540185
Create Date: 2026-12-16 20:03:54.307817

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd87f0adb90fc'
down_revision: Union[str, Sequence[str], None] = ('5993d9f012ef', 'd1d004540185')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
