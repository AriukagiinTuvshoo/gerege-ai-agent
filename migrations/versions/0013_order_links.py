"""Reserve one QPay invoice per order before calling the provider."""
from alembic import op
import sqlalchemy as sa

revision = "0013_order_links"
down_revision = "0012_reply_meter"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "order_invoices",
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("registrations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("page_id", sa.String(128), nullable=False),
        sa.Column("invoice_id", sa.String(96), unique=True, nullable=False),
    )


def downgrade():
    op.drop_table("order_invoices")
