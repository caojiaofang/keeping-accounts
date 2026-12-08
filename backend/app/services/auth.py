from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import ServiceError
from app.integrations.profile_avatar import prepare_profile_avatar
from app.integrations.wechat import WeChatClient
from app.repositories.users import (
    NicknameInUseError,
    find_user,
    find_user_by_handle,
    update_user_nickname,
    update_user_profile,
    upsert_wechat_user,
)
from app.schemas.auth import AccountLookupResponse, LoginResponse, UserResponse
from app.services.sessions import SessionStore, unauthorized


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        sessions: SessionStore,
        wechat: WeChatClient,
        settings: Settings,
    ):
        self.session = session
        self.sessions = sessions
        self.wechat = wechat
        self.settings = settings

    async def login(self, code: str, client_ip: str) -> LoginResponse:
        await self.sessions.check_login_rate(client_ip)
        identity = await self.wechat.exchange_code(code)
        try:
            async with self.session.begin():
                user, is_new_user = await upsert_wechat_user(
                    self.session, self.settings.wechat_app_id, identity.openid
                )
        except SQLAlchemyError:
            raise ServiceError(503, "用户信息保存失败，请重新获取 code 后重试") from None
        token = await self.sessions.issue(user.id)
        return LoginResponse(
            access_token=token,
            expires_in=self.settings.auth_session_ttl_seconds,
            is_new_user=is_new_user,
            user=UserResponse.model_validate(user),
        )

    async def current_user(self, token: str) -> UserResponse:
        user_id = await self.sessions.resolve(token)
        try:
            user = await find_user(self.session, user_id, self.settings.wechat_app_id)
        except SQLAlchemyError:
            raise ServiceError(503, "用户信息暂时不可用，请稍后重试") from None
        if user is None:
            raise unauthorized()
        return UserResponse.model_validate(user)

    async def update_profile(self, token: str, nickname: str) -> UserResponse:
        user_id = await self.sessions.resolve(token)
        try:
            async with self.session.begin():
                user = await update_user_nickname(
                    self.session, user_id, self.settings.wechat_app_id, nickname
                )
                if user is None:
                    raise unauthorized()
                result = UserResponse.model_validate(user)
        except NicknameInUseError:
            raise ServiceError(409, "昵称已存在，请换一个昵称") from None
        except SQLAlchemyError:
            raise ServiceError(503, "昵称保存失败，请稍后重试") from None
        return result

    async def update_account_handle(self, token: str, handle: str) -> UserResponse:
        user_id = await self.sessions.resolve(token)
        try:
            async with self.session.begin():
                user = await update_user_profile(
                    self.session, user_id, self.settings.wechat_app_id, account_handle=handle
                )
                if user is None:
                    raise unauthorized()
                return UserResponse.model_validate(user)
        except IntegrityError as error:
            constraint = getattr(error.orig.__cause__, "constraint_name", None)
            if constraint == "uq_users_app_account_handle":
                raise ServiceError(409, "墨记号已被使用，请换一个") from None
            raise ServiceError(503, "墨记号保存失败，请稍后重试") from None
        except SQLAlchemyError:
            raise ServiceError(503, "墨记号保存失败，请稍后重试") from None

    async def update_avatar(self, token: str, data_url: str) -> UserResponse:
        user_id = await self.sessions.resolve(token)
        avatar = await run_in_threadpool(prepare_profile_avatar, data_url)
        try:
            async with self.session.begin():
                user = await update_user_profile(
                    self.session, user_id, self.settings.wechat_app_id, avatar_data_url=avatar
                )
                if user is None:
                    raise unauthorized()
                return UserResponse.model_validate(user)
        except SQLAlchemyError:
            raise ServiceError(503, "头像保存失败，请稍后重试") from None

    async def lookup_account(self, token: str, handle: str) -> AccountLookupResponse:
        await self.current_user(token)
        try:
            user = await find_user_by_handle(self.session, self.settings.wechat_app_id, handle)
        except SQLAlchemyError:
            raise ServiceError(503, "暂时无法查找用户，请稍后重试") from None
        if user is None:
            raise ServiceError(404, "未找到该墨记号，请核对后重试")
        return AccountLookupResponse.model_validate(user)
