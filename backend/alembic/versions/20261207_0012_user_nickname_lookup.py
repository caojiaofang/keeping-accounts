"""增加账号昵称查重索引，保留历史昵称。"""

from alembic import op

revision = "0012_user_nickname_lookup"
down_revision = "0011_savings_assistant"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_users_wechat_app_id_nickname", "users", ["wechat_app_id", "nickname"])


def downgrade():
    op.drop_index("ix_users_wechat_app_id_nickname", table_name="users")
