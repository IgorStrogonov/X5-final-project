"""Add the equipment catalogue and resource assignments."""

import sqlalchemy as sa
from alembic import op

revision = "0002_equipment"
down_revision = "0001_booking_core"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "equipment",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
    )
    op.create_table(
        "resource_equipment",
        sa.Column("resource_id", sa.BigInteger(), sa.ForeignKey("resources.id"), primary_key=True),
        sa.Column("equipment_id", sa.BigInteger(), sa.ForeignKey("equipment.id"), primary_key=True),
    )
    op.create_index(
        "ix_resource_equipment_equipment_resource", "resource_equipment",
        ["equipment_id", "resource_id"],
    )


def downgrade():
    op.drop_table("resource_equipment")
    op.drop_table("equipment")
