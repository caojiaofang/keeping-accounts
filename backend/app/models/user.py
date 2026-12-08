"""微信用户。openid 和墨记号均在同一个小程序内唯一。"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("wechat_app_id", "openid", name="uq_users_wechat_app_id_openid"),
        UniqueConstraint("wechat_app_id", "account_handle", name="uq_users_app_account_handle"),
        CheckConstraint("account_handle = lower(account_handle)", name="account_handle_lowercase"),
        Index("ix_users_wechat_app_id_nickname", "wechat_app_id", "nickname"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    wechat_app_id: Mapped[str] = mapped_column(String(18), nullable=False)
    openid: Mapped[str] = mapped_column(String(128), nullable=False)
    nickname: Mapped[str | None] = mapped_column(String(12), nullable=True)
    avatar_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_handle: Mapped[str] = mapped_column(
        String(30),
        default=lambda: f"moji_{uuid4().hex[:22]}",
        server_default=text(
            "('moji_' || substr(replace(CAST(gen_random_uuid() AS text), '-', ''), 1, 22))"
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_login_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
