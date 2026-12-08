"""按完整墨记号发送邀请，由绑定的收件账号决定是否加入。"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.core.errors import ServiceError
from app.models.ledger import Book
from app.models.shared import DirectBookInvitation
from app.models.user import User
from app.schemas.shared import (
    DirectInvitationPage,
    DirectInvitationResponse,
    InviteTarget,
    SendDirectInvitation,
)
from app.services.shared import SharedBookService

PAGE_SIZE = 20


class DirectInvitationService:
    def __init__(self, shared: SharedBookService):
        self.shared = shared
        self.session = shared.session
        self.user_id = shared.user_id
        self.app_id = shared.settings.wechat_app_id

    async def recipient(self, book_id: UUID, handle: str, expected_id: UUID | None = None):
        query = select(User.id, User.account_handle, User.nickname).where(
            User.wechat_app_id == self.app_id, User.account_handle == handle
        )
        if expected_id is not None:
            query = query.where(User.id == expected_id)
        target = (await self.session.execute(query)).one_or_none()
        if target is None:
            raise ServiceError(404, "未找到该墨记号，请核对后重新查找")
        if target.id == self.user_id:
            raise ServiceError(422, "不能邀请自己的账号")
        member = await self.shared.member(book_id, target.id)
        if member and member.status == "active":
            raise ServiceError(409, "对方已经是这个账本的成员")
        return InviteTarget(
            user_id=target.id, account_handle=target.account_handle, nickname=target.nickname
        )

    async def lookup(self, book_id: UUID, handle: str) -> InviteTarget:
        await self.shared.managed_book(book_id, write=False)
        return await self.recipient(book_id, handle)

    async def send(self, book_id: UUID, body: SendDirectInvitation):
        await self.shared.managed_book(book_id)
        existing = await self.session.get(DirectBookInvitation, body.id)
        if existing is not None:
            if (existing.book_id, existing.recipient_id, existing.invited_by) != (
                book_id,
                body.recipient_id,
                self.user_id,
            ):
                raise ServiceError(409, "邀请请求已被使用，请重新操作")
            return await self.detail(body.id)

        await self.recipient(book_id, body.account_handle, body.recipient_id)
        now = datetime.now(UTC)
        pending = await self.session.scalar(
            select(DirectBookInvitation.id)
            .where(
                DirectBookInvitation.book_id == book_id,
                DirectBookInvitation.recipient_id == body.recipient_id,
                DirectBookInvitation.status == "pending",
                DirectBookInvitation.expires_at > now,
            )
            .limit(1)
        )
        if pending:
            raise ServiceError(409, "已经邀请过这位用户，正在等待对方处理")
        saved = await self.session.scalar(
            insert(DirectBookInvitation)
            .values(
                id=body.id,
                book_id=book_id,
                invited_by=self.user_id,
                recipient_id=body.recipient_id,
                expires_at=now + timedelta(days=7),
            )
            .on_conflict_do_nothing(index_elements=[DirectBookInvitation.id])
            .returning(DirectBookInvitation.id)
        )
        if saved is None:
            raise ServiceError(409, "邀请请求已被使用，请重新操作")
        self.shared.ledger.activity(book_id, "invite", body.recipient_id)
        result = await self.detail(saved)
        await self.session.commit()
        return result

    async def inbox(self, before: UUID | None):
        return await self.list_page(DirectBookInvitation.recipient_id == self.user_id, before)

    async def sent(self, book_id: UUID, before: UUID | None):
        await self.shared.managed_book(book_id, write=False)
        return await self.list_page(
            (DirectBookInvitation.book_id == book_id)
            & (DirectBookInvitation.invited_by == self.user_id),
            before,
        )

    @staticmethod
    def query():
        inviter, recipient = aliased(User), aliased(User)
        return (
            select(
                DirectBookInvitation,
                Book.name,
                inviter.nickname,
                recipient.nickname,
                recipient.account_handle,
            )
            .join(Book, Book.id == DirectBookInvitation.book_id)
            .join(inviter, inviter.id == DirectBookInvitation.invited_by)
            .join(recipient, recipient.id == DirectBookInvitation.recipient_id)
        )

    @staticmethod
    def response(row) -> DirectInvitationResponse:
        invite, book_name, inviter, recipient, handle = row
        status = invite.status
        if status == "pending" and invite.expires_at <= datetime.now(UTC):
            status = "expired"
        return DirectInvitationResponse(
            id=invite.id,
            book_id=invite.book_id,
            book_name=book_name,
            inviter_name=inviter or "墨记用户",
            recipient_name=recipient or "墨记用户",
            recipient_handle=handle,
            status=status,
            expires_at=int(invite.expires_at.timestamp() * 1000),
        )

    async def detail(self, invite_id: UUID):
        query = self.query().where(DirectBookInvitation.id == invite_id)
        return self.response((await self.session.execute(query)).one())

    async def list_page(self, scope, before: UUID | None):
        query = self.query().where(scope)
        if before is not None:
            cursor = (
                await self.session.execute(
                    select(DirectBookInvitation.created_at, DirectBookInvitation.id).where(
                        scope, DirectBookInvitation.id == before
                    )
                )
            ).one_or_none()
            if cursor is None:
                raise ServiceError(404, "邀请记录不存在")
            query = query.where(
                tuple_(DirectBookInvitation.created_at, DirectBookInvitation.id) < tuple(cursor)
            )
        rows = (
            await self.session.execute(
                query.order_by(
                    DirectBookInvitation.created_at.desc(), DirectBookInvitation.id.desc()
                ).limit(PAGE_SIZE + 1)
            )
        ).all()
        items = [self.response(row) for row in rows[:PAGE_SIZE]]
        return DirectInvitationPage(
            items=items, next_cursor=items[-1].id if len(rows) > PAGE_SIZE else None
        )

    async def respond(self, invite_id: UUID, decision: str):
        invite = await self.session.get(DirectBookInvitation, invite_id)
        if invite is None or invite.recipient_id != self.user_id:
            raise ServiceError(404, "邀请不存在或无权处理")

        # 所有成员和邀请变更先锁账本行，等待后重新读取邀请状态。
        book = await self.session.scalar(
            select(Book)
            .where(Book.id == invite.book_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        await self.session.refresh(invite)
        if invite.status == decision:
            return await self.detail(invite_id)
        if invite.status in {"accepted", "declined"}:
            raise ServiceError(409, "这份邀请已处理，请刷新查看")
        if (
            invite.status != "pending"
            or invite.expires_at <= datetime.now(UTC)
            or book is None
            or book.status != "active"
            or book.owner_id != invite.invited_by
        ):
            raise ServiceError(410, "这份邀请已失效，请联系创建者")

        if decision == "accepted":
            nickname = await self.session.scalar(
                select(User.nickname).where(User.id == self.user_id)
            )
            await self.shared.join_member(book, invite.id, nickname or "家庭成员")
        invite.status = decision
        result = await self.detail(invite.id)
        await self.session.commit()
        return result

    async def revoke(self, book_id: UUID, invite_id: UUID):
        await self.shared.managed_book(book_id)
        invite = await self.session.get(DirectBookInvitation, invite_id, populate_existing=True)
        if invite is None or invite.book_id != book_id or invite.invited_by != self.user_id:
            raise ServiceError(404, "邀请不存在或无权处理")
        if invite.status == "revoked":
            return await self.detail(invite.id)
        if invite.status != "pending" or invite.expires_at <= datetime.now(UTC):
            raise ServiceError(409, "这份邀请已处理或失效，请刷新查看")

        invite.status = "revoked"
        self.shared.ledger.activity(book_id, "revoke_invite", invite.recipient_id)
        result = await self.detail(invite.id)
        await self.session.commit()
        return result
