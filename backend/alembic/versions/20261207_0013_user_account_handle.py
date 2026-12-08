"""为已有账号补齐可查找的唯一墨记号。"""

import sqlalchemy as sa

from alembic import op

revision = "0013_user_account_handle"
down_revision = "0012_user_nickname_lookup"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "account_handle",
            sa.String(30),
            nullable=False,
            server_default=sa.text(
                "('moji_' || substr(replace(CAST(gen_random_uuid() AS text), '-', ''), 1, 22))"
            ),
        ),
    )
    op.create_unique_constraint(
        "uq_users_app_account_handle", "users", ["wechat_app_id", "account_handle"]
    )
    op.create_check_constraint(
        op.f("ck_users_account_handle_lowercase"),
        "users",
        "account_handle = lower(account_handle)",
    )


def downgrade():
    op.drop_column("users", "account_handle")
