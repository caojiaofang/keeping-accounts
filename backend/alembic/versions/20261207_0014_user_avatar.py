"""为账号增加由用户主动设置的头像。"""

import sqlalchemy as sa

from alembic import op

revision = "0014_user_avatar"
down_revision = "0013_user_account_handle"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("avatar_data_url", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("users", "avatar_data_url")
