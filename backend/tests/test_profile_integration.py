"""在本机临时 PostgreSQL 中验证昵称迁移、真实提交、重新登录和账号隔离。"""

import asyncio
import base64
import os
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from alembic.config import Config
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.api.auth_deps import get_session_store, get_wechat_client
from app.api.deps import get_db, get_redis
from app.core.config import BACKEND_DIR, Settings
from app.core.errors import ServiceError
from app.main import create_app
from app.models.user import User
from app.services.admin import AdminService
from app.services.auth import AuthService
from app.services.sessions import unauthorized

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("MOJI_RUN_INTEGRATION_TESTS") != "1", reason="需显式启用本机昵称集成测试"
    ),
]


def test_nickname_migration_and_account_persistence():
    asyncio.run(roundtrip(local_database_url()))


@pytest.mark.parametrize(
    ("method", "field", "value"),
    [
        ("update_profile", "nickname", "共同抢的昵称"),
        ("update_account_handle", "account_handle", "target_handle"),
    ],
)
def test_concurrent_updates_allow_only_one_account_to_claim_a_name(method, field, value):
    asyncio.run(concurrent_updates(local_database_url(), method, field, value))


def local_database_url():
    value = os.getenv("MOJI_PROFILE_TEST_URL")
    if not value:
        pytest.skip("未提供本机昵称测试库")
    url = make_url(value)
    if (
        url.drivername != "postgresql+asyncpg"
        or url.host not in {"127.0.0.1", "localhost", "::1"}
        or url.database != "moji_profile_test"
    ):
        raise RuntimeError("昵称验证仅允许本机 moji_profile_test，不使用开发或正式库")
    return url


async def roundtrip(url):
    schema = "profile_test_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"timeout": 10, "command_timeout": 30})
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                config = Config(str(BACKEND_DIR / "alembic.ini"), stdout=StringIO())
                config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))

                def migrate(sync_connection, target, *, downgrade=False):
                    config.attributes["connection"] = sync_connection
                    action = command.downgrade if downgrade else command.upgrade
                    action(config, target)

                await connection.run_sync(migrate, "0006_budget")
                settings = Settings(
                    _env_file=None,
                    app_env="test",
                    database_url=None,
                    redis_url=None,
                    book_invite_secret="test-invitation-secret-" * 3,
                )
                users = [uuid4() for _ in range(3)]
                for index, user_id in enumerate(users):
                    await connection.execute(
                        text(
                            "INSERT INTO users (id, wechat_app_id, openid) "
                            "VALUES (:id, :app_id, :openid)"
                        ),
                        {
                            "id": user_id,
                            "app_id": settings.wechat_app_id if index < 2 else "other-app",
                            "openid": str(user_id),
                        },
                    )
                await connection.run_sync(migrate, "head")
                assert await connection.scalar(text("SELECT nickname FROM users LIMIT 1")) is None
                rows = await connection.execute(text("SELECT id, account_handle FROM users"))
                handles = dict(rows.all())
                assert len(set(handles.values())) == 3
                assert all(handle.startswith("moji_") for handle in handles.values())
                await connection.execute(
                    text("UPDATE users SET nickname = :nickname WHERE id = :id"),
                    {"nickname": "一二三四五六七八九十甲乙", "id": users[2]},
                )
                tokens = {chr(97 + index) * 43: user_id for index, user_id in enumerate(users)}

                async def resolve(token):
                    if token not in tokens:
                        raise unauthorized()
                    return tokens[token]

                async def issue(user_id):
                    token = "d" * 43
                    tokens[token] = user_id
                    return token

                async def database():
                    async with AsyncSession(
                        bind=connection,
                        expire_on_commit=False,
                        join_transaction_mode="create_savepoint",
                    ) as session:
                        yield session

                app = create_app(settings)
                app.dependency_overrides[get_db] = database
                app.dependency_overrides[get_redis] = lambda: SimpleNamespace(
                    eval=AsyncMock(return_value=1)
                )
                app.dependency_overrides[get_session_store] = lambda: SimpleNamespace(
                    resolve=resolve, issue=issue, check_login_rate=AsyncMock()
                )
                app.dependency_overrides[get_wechat_client] = lambda: SimpleNamespace(
                    exchange_code=AsyncMock(return_value=SimpleNamespace(openid=str(users[0])))
                )
                header = {"Authorization": "Bearer " + "a" * 43}
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    saved = await client.put(
                        "/api/v1/auth/me",
                        headers=header,
                        json={"nickname": "  一二三四五六七八九十甲乙  "},
                    )
                    assert saved.status_code == 200, saved.text
                    assert saved.json()["nickname"] == "一二三四五六七八九十甲乙"
                    assert saved.headers["Cache-Control"] == "no-store"
                    # 新请求使用新的数据库会话，确认读取的是已提交的昵称。
                    restored = await client.get("/api/v1/auth/me", headers=header)
                    assert restored.json()["nickname"] == saved.json()["nickname"]
                    assert (
                        await connection.scalar(
                            text("SELECT nickname FROM users WHERE id = :id"), {"id": users[0]}
                        )
                        == saved.json()["nickname"]
                    )
                    second = await client.get(
                        "/api/v1/auth/me", headers={"Authorization": "Bearer " + "b" * 43}
                    )
                    assert second.json()["nickname"] is None
                    same_name = {"nickname": " " + saved.json()["nickname"] + " "}
                    conflict = await client.put(
                        "/api/v1/auth/me",
                        headers={"Authorization": "Bearer " + "b" * 43},
                        json=same_name,
                    )
                    assert conflict.status_code == 409
                    assert conflict.json() == {"detail": "昵称已存在，请换一个昵称"}
                    assert (
                        await connection.scalar(
                            text("SELECT nickname FROM users WHERE id = :id"), {"id": users[1]}
                        )
                        is None
                    )
                    retry = await client.put("/api/v1/auth/me", headers=header, json=same_name)
                    assert retry.status_code == 200
                    assert retry.json()["nickname"] == saved.json()["nickname"]
                    for token in ("c" * 43, "z" * 43):
                        rejected = await client.put(
                            "/api/v1/auth/me",
                            headers={"Authorization": "Bearer " + token},
                            json={"nickname": "不能越权修改"},
                        )
                        assert rejected.status_code == 401
                    relogin = await client.post(
                        "/api/v1/auth/wechat/login", json={"code": "test-code"}
                    )
                    assert relogin.status_code == 200, relogin.text
                    assert relogin.json()["is_new_user"] is False
                    assert relogin.json()["user"]["nickname"] == saved.json()["nickname"]
                    assert relogin.json()["user"]["id"] == str(users[0])
                    assert relogin.json()["user"]["account_handle"] == handles[users[0]]

                    await check_account_handles(client, handles, users, saved.json()["nickname"])
                    await check_profile_avatar(client)
                    await check_direct_invitations(client, handles[users[1]])

                    await check_shared_nicknames(client, users, saved.json()["nickname"])

                async with AsyncSession(
                    bind=connection, join_transaction_mode="create_savepoint"
                ) as session:
                    admin = AdminService(session)
                    detail = await admin.user(users[0])
                    listing = await admin.users(str(users[0]), 1, 20)
                    assert detail.nickname == saved.json()["nickname"]
                    assert listing.items[0].nickname == detail.nickname
                    assert (await admin.user(users[1])).nickname == "家人账号昵称"

                await connection.run_sync(migrate, "0006_budget", downgrade=True)
                assert await connection.scalar(text("SELECT count(*) FROM users")) == 3
                await connection.run_sync(migrate, "head")
                assert await connection.scalar(text("SELECT count(*) FROM users")) == 3
                assert await connection.scalar(text("SELECT nickname FROM users LIMIT 1")) is None
                await connection.run_sync(migrate, "0011_savings_assistant", downgrade=True)
                await connection.execute(
                    text("UPDATE users SET nickname = '历史重名' WHERE wechat_app_id = :app_id"),
                    {"app_id": settings.wechat_app_id},
                )
                await connection.run_sync(migrate, "head")
                assert (
                    await connection.scalar(
                        text("SELECT count(*) FROM users WHERE nickname = '历史重名'")
                    )
                    == 2
                )
            finally:
                await transaction.rollback()
            assert not await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = :schema)"),
                {"schema": schema},
            )
    finally:
        await engine.dispose()


async def check_account_handles(client, handles, users, nickname):
    owner = {"Authorization": "Bearer " + "a" * 43}
    member = {"Authorization": "Bearer " + "b" * 43}
    rename_path = "/api/v1/auth/me/account-handle"
    lookup_path = "/api/v1/auth/users/lookup"

    saved = await client.put(rename_path, headers=owner, json={"account_handle": " June-Home_06 "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["id"] == str(users[0])
    assert saved.json()["nickname"] == nickname
    assert saved.json()["account_handle"] == "june-home_06"

    query = {"account_handle": "JUNE-HOME_06"}
    assert (await client.post(lookup_path, json=query)).status_code == 401
    found = await client.post(lookup_path, headers=member, json=query)
    assert found.json() == {"account_handle": "june-home_06", "nickname": nickname}
    assert found.headers["Cache-Control"] == "no-store"
    conflict = await client.put(rename_path, headers=member, json=query)
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "墨记号已被使用，请换一个"}
    assert (await client.put(rename_path, headers=owner, json=query)).status_code == 200
    unchanged = await client.get("/api/v1/auth/me", headers=member)
    assert unchanged.json()["account_handle"] == handles[users[1]]

    for missing in (handles[users[0]], handles[users[2]], "june-home"):
        response = await client.post(lookup_path, headers=member, json={"account_handle": missing})
        assert response.status_code == 404
    invalid = await client.put(rename_path, headers=owner, json={"account_handle": "数字不合法"})
    assert invalid.status_code == 422


async def check_profile_avatar(client):
    owner = {"Authorization": "Bearer " + "a" * 43}
    member = {"Authorization": "Bearer " + "b" * 43}
    path = "/api/v1/auth/me/avatar"
    image = BytesIO()
    metadata = Image.Exif()
    metadata[270] = "private-description"
    Image.new("RGBA", (400, 240), (80, 100, 120, 180)).save(image, "PNG", exif=metadata)
    selected = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode("ascii")
    assert (await client.put(path, json={"avatar_data_url": selected})).status_code == 401
    original = await client.get("/api/v1/auth/me", headers=owner)
    assert original.json()["avatar_data_url"] is None
    saved = await client.put(path, headers=owner, json={"avatar_data_url": selected})
    assert saved.status_code == 200, saved.text
    avatar = saved.json()["avatar_data_url"]
    header, encoded = avatar.split(",", 1)
    assert header == "data:image/jpeg;base64"
    with Image.open(BytesIO(base64.b64decode(encoded))) as thumbnail:
        assert thumbnail.size == (160, 160)
        assert not thumbnail.getexif()
    invalid = await client.put(
        path, headers=owner, json={"avatar_data_url": "https://example.org/x"}
    )
    assert invalid.status_code == 422
    assert (await client.get("/api/v1/auth/me", headers=owner)).json()["avatar_data_url"] == avatar
    assert (await client.get("/api/v1/auth/me", headers=member)).json()["avatar_data_url"] is None


async def check_direct_invitations(client, recipient_handle):
    owner = {"Authorization": "Bearer " + "a" * 43}
    recipient = {"Authorization": "Bearer " + "b" * 43}
    base = "/api/v1"
    book_id = str(uuid4())
    book_path = f"{base}/books/{book_id}"
    send_path = f"{book_path}/direct-invitations"
    lookup = f"{send_path}/lookup"
    inbox = f"{base}/book-invitations/inbox"
    created = await client.post(
        f"{base}/books",
        headers=owner,
        json={"id": book_id, "name": "站内邀请测试", "kind": "shared"},
    )
    assert created.status_code == 200, created.text
    query = {"account_handle": recipient_handle.upper()}
    assert (await client.post(lookup, headers=recipient, json=query)).status_code == 404
    unknown = await client.post(lookup, headers=owner, json={"account_handle": "moji_0"})
    assert unknown.status_code == 404
    person = await client.post(lookup, headers=owner, json=query)
    assert person.status_code == 200, person.text
    assert set(person.json()) == {"userId", "accountHandle", "nickname"}
    assert person.json()["accountHandle"] == recipient_handle

    payload = {"recipientId": person.json()["userId"], "accountHandle": recipient_handle}

    async def send(invite_id):
        return await client.post(send_path, headers=owner, json={**payload, "id": invite_id})

    async def respond(invite_id, decision, headers=recipient):
        return await client.post(
            f"{base}/book-invitations/{invite_id}/decision",
            headers=headers,
            json={"decision": decision},
        )

    wrong_account = await client.post(
        send_path,
        headers=owner,
        json={**payload, "id": str(uuid4()), "recipientId": str(uuid4())},
    )
    assert wrong_account.status_code == 404
    first = str(uuid4())
    sent = await send(first)
    assert sent.status_code == 200, sent.text
    assert (await send(first)).json() == sent.json()
    assert (await send(str(uuid4()))).status_code == 409
    received = await client.get(inbox, headers=recipient)
    assert received.json() == {"items": [sent.json()], "nextCursor": None}
    assert (await client.get(inbox, headers=owner)).json()["items"] == []
    assert (await client.get(inbox)).status_code == 401
    assert (await client.get(inbox + f"?before={first}", headers=owner)).status_code == 404
    older = await client.get(inbox + f"?before={first}", headers=recipient)
    assert older.json() == {"items": [], "nextCursor": None}
    assert (await client.get(book_path, headers=recipient)).status_code == 404
    assert (await respond(first, "accepted", headers=owner)).status_code == 404
    assert (await respond(first, "declined")).json()["status"] == "declined"
    assert (await send(first)).json()["status"] == "declined"
    assert (await respond(first, "accepted")).status_code == 409
    assert (await client.get(book_path, headers=recipient)).status_code == 404

    second = str(uuid4())
    assert (await send(second)).status_code == 200
    revoked = await client.delete(f"{send_path}/{second}", headers=owner)
    assert revoked.json()["status"] == "revoked"
    assert (await respond(second, "accepted")).status_code == 410

    third = str(uuid4())
    assert (await send(third)).status_code == 200
    assert (await respond(third, "accepted")).json()["status"] == "accepted"
    book = (await client.get(book_path, headers=recipient)).json()
    assert len(book["members"]) == 2
    assert (await respond(third, "accepted")).status_code == 200
    assert (await client.get(book_path, headers=owner)).json()["version"] == book["version"]
    assert (await client.post(lookup, headers=owner, json=query)).status_code == 409
    member_path = f"{book_path}/members/{payload['recipientId']}?version={book['version']}"
    removed = await client.delete(member_path, headers=owner)
    assert removed.status_code == 200
    assert (await respond(third, "accepted")).status_code == 200
    assert (await client.get(book_path, headers=recipient)).status_code == 404

    fourth = str(uuid4())
    assert (await send(fourth)).status_code == 200
    closed = await client.post(
        f"{book_path}/close", headers=owner, json={"version": removed.json()["version"]}
    )
    assert closed.status_code == 204
    assert (await respond(fourth, "accepted")).status_code == 410


async def concurrent_updates(url, method, field, value):
    schema = "profile_race_" + uuid4().hex
    engine = create_async_engine(
        url,
        connect_args={"timeout": 10, "command_timeout": 30},
        execution_options={"schema_translate_map": {None: schema}},
    )
    settings = Settings(_env_file=None, app_env="test", database_url=None, redis_url=None)
    accounts = [uuid4(), uuid4()]

    async def claim(user_id):
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            sessions = SimpleNamespace(resolve=AsyncMock(return_value=user_id))
            service = AuthService(session, sessions, None, settings)
            try:
                await getattr(service, method)(str(user_id), value)
            except ServiceError as error:
                return error.status_code
            return 200

    try:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
            await connection.run_sync(User.__table__.create)
            await connection.execute(
                User.__table__.insert(),
                [
                    {"id": uid, "wechat_app_id": settings.wechat_app_id, "openid": str(uid)}
                    for uid in accounts
                ],
            )
        assert sorted(await asyncio.gather(*(claim(uid) for uid in accounts))) == [200, 409]
        async with engine.connect() as connection:
            assert (
                await connection.scalar(
                    select(func.count()).select_from(User).where(getattr(User, field) == value)
                )
                == 1
            )
    finally:
        try:
            async with engine.begin() as connection:
                await connection.execute(DropSchema(schema, if_exists=True, cascade=True))
        finally:
            await engine.dispose()


async def check_shared_nicknames(client, users, owner_name):
    """真实成员列表、邀请、改名和转让都使用账号昵称，角色独立保留。"""
    owner = {"Authorization": "Bearer " + "a" * 43}
    member = {"Authorization": "Bearer " + "b" * 43}
    book_id = str(uuid4())
    created = await client.post(
        "/api/v1/books",
        headers=owner,
        json={"id": book_id, "name": "家庭昵称验证", "kind": "shared", "memberName": "创建者"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["members"][0]["name"] == owner_name
    assert created.json()["members"][0]["role"] == "owner"
    invitation = await client.post(
        f"/api/v1/books/{book_id}/invitations", headers=owner, json={"id": str(uuid4())}
    )
    assert invitation.status_code == 200, invitation.text
    token = invitation.json()["token"]
    preview = await client.post("/api/v1/book-invitations/preview", json={"token": token})
    assert preview.json()["inviterName"] == owner_name
    joined = await client.post(
        "/api/v1/book-invitations/accept",
        headers=member,
        json={"token": token, "name": "原账本称呼"},
    )
    assert joined.status_code == 200, joined.text
    assert (
        next(m for m in joined.json()["members"] if m["userId"] == str(users[1]))["name"]
        == "原账本称呼"
    )
    changed = await client.put("/api/v1/auth/me", headers=member, json={"nickname": "家人账号昵称"})
    assert changed.status_code == 200
    members = await client.get(f"/api/v1/books/{book_id}/members", headers=owner)
    names = {m["userId"]: m for m in members.json()}
    assert names[str(users[0])]["name"] == owner_name
    assert names[str(users[1])]["name"] == "家人账号昵称"
    assert names[str(users[0])]["role"] == "owner"
    book = await client.get(f"/api/v1/books/{book_id}", headers=owner)
    transferred = await client.post(
        f"/api/v1/books/{book_id}/transfer",
        headers=owner,
        json={"userId": str(users[1]), "version": book.json()["version"]},
    )
    assert transferred.status_code == 200, transferred.text
    new_owner = next(m for m in transferred.json()["members"] if m["role"] == "owner")
    assert new_owner["userId"] == str(users[1]) and new_owner["name"] == "家人账号昵称"
