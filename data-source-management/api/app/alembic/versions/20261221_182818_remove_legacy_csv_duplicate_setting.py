"""remove legacy csv duplicate setting

Revision ID: efaabc6bafe9
Revises: 5069b8594760
Create Date: 2026-12-21 18:28:18.825393

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "efaabc6bafe9"
down_revision: Union[str, Sequence[str], None] = "5069b8594760"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Remove only the retired positional/header duplication flag."""
    op.execute("""
        UPDATE parser_csv
        SET pandas_read_csv = (pandas_read_csv::jsonb - 'duplicate')::json
        WHERE json_typeof(pandas_read_csv) = 'object'
          AND pandas_read_csv -> 'duplicate' IS NOT NULL
        """)


def downgrade() -> None:
    """Original flag values cannot be recovered. Older parsers default to false."""
    pass
