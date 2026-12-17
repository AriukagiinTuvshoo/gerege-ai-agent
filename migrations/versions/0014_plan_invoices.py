"""Separate platform subscriptions from branch customer invoices."""
import sqlalchemy as sa
from alembic import op

revision = "0014_plan_invoices"
down_revision = "0013_order_links"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "plan_invoices",
        sa.Column("reference", sa.String(40), primary_key=True),
        sa.Column("page_id", sa.String(128), sa.ForeignKey("signup_workspaces.page_id", ondelete="SET NULL"), nullable=True),
        sa.Column("pending_owner", sa.String(128), unique=True),
        sa.Column("plan", sa.String(16), nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("created", sa.BigInteger, nullable=False),
        sa.Column("starts", sa.BigInteger),
        sa.Column("ends", sa.BigInteger),
        sa.Column("auto_invoice", sa.Integer, nullable=False),
        sa.Column("provider_invoice", sa.String(128), unique=True),
        sa.Column("provider_payment", sa.String(128), unique=True),
        sa.Column("checkout", sa.Text),
        sa.Column("refund_requested", sa.BigInteger),
    )
    op.create_index("ix_plan_expiry", "plan_invoices", ["page_id", "ends"])


def downgrade():
    op.drop_table("plan_invoices")
