from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class NicknameInUseError(Exception):
    """其他账号已使用该昵称。"""


async def upsert_wechat_user(session: AsyncSession, app_id: str, openid: str) -> tuple[User, bool]:
    candidate_id = uuid4()
    statement = (
        insert(User)
        .values(id=candidate_id, wechat_app_id=app_id, openid=openid)
        .on_conflict_do_update(
            constraint="uq_users_wechat_app_id_openid",
            set_={"last_login_at": func.now()},
        )
        .returning(User)
        .execution_options(populate_existing=True)
    )
    user = (await session.scalars(statement)).one()
    return user, user.id == candidate_id


async def find_user(session: AsyncSession, user_id: UUID, app_id: str) -> User | None:
    return await session.scalar(
        select(User).where(User.id == user_id, User.wechat_app_id == app_id)
    )


async def find_user_by_handle(session: AsyncSession, app_id: str, handle: str) -> User | None:
    return await session.scalar(
        select(User).where(User.wechat_app_id == app_id, User.account_handle == handle)
    )


async def update_user_profile(
    session: AsyncSession, user_id: UUID, app_id: str, **values: str
) -> User | None:
    return await session.scalar(
        update(User)
        .where(User.id == user_id, User.wechat_app_id == app_id)
        .values(**values)
        .returning(User)
    )


async def update_user_nickname(
    session: AsyncSession, user_id: UUID, app_id: str, nickname: str
) -> User | None:
    # 同一小程序内对同一昵称串行查重并写入，锁随当前事务释放。
    lock_key = f"user-nickname:{app_id}:{nickname}"
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
    user = await session.scalar(
        select(User)
        .where(User.id == user_id, User.wechat_app_id == app_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or user.nickname == nickname:
        return user

    occupied = select(User.id).where(User.wechat_app_id == app_id, User.nickname == nickname)
    if await session.scalar(select(occupied.exists())):
        raise NicknameInUseError
    user.nickname = nickname
    return user
