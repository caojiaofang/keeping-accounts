"""增加绑定受邀账号的多人账本站内邀请。"""

import sqlalchemy as sa

from alembic import op

revision = "0015_direct_book_invitations"
down_revision = "0014_user_avatar"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "direct_book_invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("book_id", sa.Uuid(), sa.ForeignKey("books.id"), nullable=False),
        sa.Column("invited_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'declined', 'revoked')", name="valid_status"
        ),
        sa.CheckConstraint("invited_by <> recipient_id", name="different_accounts"),
    )
    op.create_index(
        "ix_direct_invites_inbox", "direct_book_invitations", ["recipient_id", "created_at", "id"]
    )
    op.create_index(
        "ix_direct_invites_book", "direct_book_invitations", ["book_id", "created_at", "id"]
    )


def downgrade():
    op.drop_table("direct_book_invitations")
