"""Variant display order.

Variants created together share the same created_at, so they had no stable order. Sizes
need an order that isn't alphabetical (S, M, L, XL), so each variant gets a position.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "product_variants",
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_product_variants_position_non_negative"), "product_variants", "position >= 0"
    )
    # Existing variants keep their creation order.
    op.execute(
        """
        UPDATE product_variants AS v
        SET position = ordered.n
        FROM (
            SELECT id, row_number() OVER (
                PARTITION BY product_id ORDER BY created_at, id
            ) - 1 AS n
            FROM product_variants
        ) AS ordered
        WHERE v.id = ordered.id
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_product_variants_position_non_negative"), "product_variants", type_="check"
    )
    op.drop_column("product_variants", "position")
