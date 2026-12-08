from typing import Any, Literal
from uuid import UUID

from pydantic import Field, SecretStr, field_validator

from app.schemas.auth import AccountHandleRequest
from app.schemas.ledger import LedgerSchema


class CreateInvitation(LedgerSchema):
    id: UUID
    replace: bool = False


class InvitationResponse(LedgerSchema):
    id: UUID
    token: str
    book_id: UUID
    expires_at: int
    revoked: bool = False


class InvitationToken(LedgerSchema):
    token: SecretStr = Field(min_length=1, max_length=120)


class AcceptInvitation(InvitationToken):
    name: str = Field(default="家庭成员", min_length=1, max_length=12)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class InvitationPreview(LedgerSchema):
    book_id: UUID
    book_name: str
    inviter_name: str
    expires_at: int


class InviteTarget(LedgerSchema):
    user_id: UUID
    account_handle: str
    nickname: str | None


class SendDirectInvitation(AccountHandleRequest, LedgerSchema):
    id: UUID
    recipient_id: UUID


class DirectInvitationDecision(LedgerSchema):
    decision: Literal["accepted", "declined"]


class DirectInvitationResponse(LedgerSchema):
    id: UUID
    book_id: UUID
    book_name: str
    inviter_name: str
    recipient_name: str
    recipient_handle: str
    status: Literal["pending", "accepted", "declined", "revoked", "expired"]
    expires_at: int


class DirectInvitationPage(LedgerSchema):
    items: list[DirectInvitationResponse]
    next_cursor: UUID | None


class BookVersion(LedgerSchema):
    version: int = Field(strict=True, ge=1)


class TransferBook(BookVersion):
    user_id: UUID


class ActivityResponse(LedgerSchema):
    id: UUID
    actor_id: UUID
    action: str
    target_id: UUID | None
    payload: dict[str, Any]
    created_at: int
