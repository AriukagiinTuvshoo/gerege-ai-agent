"""One reservation per inbound event. No message content or sender IDs."""
from alembic import op
import sqlalchemy as sa

revision = "0012_reply_meter"
down_revision = "0011_self_service"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "reply_meter",
        sa.Column("page_id", sa.String(128), sa.ForeignKey("pages.page_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("event_hash", sa.String(64), primary_key=True),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("expires", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_reply_period", "reply_meter", ["page_id", "period", "expires"])


def downgrade():
    op.drop_table("reply_meter")
