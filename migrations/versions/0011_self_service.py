"""Isolated Google workspaces and expiring encrypted OAuth state."""
from alembic import op
import sqlalchemy as sa

revision = "0011_self_service"
down_revision = "0010_appointment_partial_slot"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "signup_workspaces",
        sa.Column("page_id", sa.String(128), sa.ForeignKey("pages.page_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("google_subject", sa.String(64), nullable=False, unique=True),
        sa.Column("facebook_id", sa.String(32), unique=True),
        sa.Column("active", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "signup_tickets",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("signup_tickets")
    op.drop_table("signup_workspaces")
