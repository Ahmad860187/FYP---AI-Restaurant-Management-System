"""Store one published findings report per restaurant and business day."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "published_daily_findings",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.PrimaryKeyConstraint(
            "restaurant_id", "business_date", name=op.f("pk_published_daily_findings")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_published_daily_findings_restaurant_id_restaurants"),
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("published_daily_findings")
