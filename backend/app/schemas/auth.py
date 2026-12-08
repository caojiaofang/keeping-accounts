from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.integrations.profile_avatar import MAX_AVATAR_DATA_LENGTH


class WeChatLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    code: SecretStr = Field(min_length=1, max_length=256, description="wx.login 返回的一次性 code")

    @field_validator("code", mode="before")
    @classmethod
    def trim_code(cls, value):
        return value.strip() if isinstance(value, str) else value


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    openid: str
    nickname: str | None = None
    avatar_data_url: str | None = None
    account_handle: str
    created_at: datetime
    last_login_at: datetime


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    nickname: str = Field(min_length=1, max_length=12, description="用户主动设置的账号昵称")

    @field_validator("nickname", mode="before")
    @classmethod
    def trim_nickname(cls, value):
        return value.strip() if isinstance(value, str) else value


class AccountHandleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_handle: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{5,29}$")

    @field_validator("account_handle", mode="before")
    @classmethod
    def trim_handle(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("account_handle")
    @classmethod
    def canonical_handle(cls, value: str) -> str:
        return value.lower()


class AccountLookupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    account_handle: str
    nickname: str | None


class ProfileAvatarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    avatar_data_url: str = Field(min_length=1, max_length=MAX_AVATAR_DATA_LENGTH)


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    is_new_user: bool
    user: UserResponse


class AuthErrorResponse(BaseModel):
    detail: str
