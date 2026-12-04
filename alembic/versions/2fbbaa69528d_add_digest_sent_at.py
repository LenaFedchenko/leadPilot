from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '2fbbaa69528d'
down_revision: Union[str, Sequence[str], None] = '82bfb49dd3db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('leads', sa.Column('digest_sent_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('leads', 'digest_sent_at')
