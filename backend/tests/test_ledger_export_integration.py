"""隔离数据库验证账单导出范围、历史分类和成员权限。"""

import asyncio
import os
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import insert, update
from test_budget_plan_integration import local_api

from app.models.ledger import BookCategory, LedgerEntry
from app.models.shared import BookMember

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("MOJI_RUN_INTEGRATION_TESTS") != "1",
        reason="需显式启用本机账单导出测试",
    ),
]


def test_monthly_export_scope_and_revoked_member():
    asyncio.run(monthly_export())


async def monthly_export():
    async with local_api() as api:
        personal_book, shared_book, other_book = api.books
        owner, member, _ = api.users
        category_id = "c_" + "1" * 20
        dates = [date(2024, 1, 31), date(2024, 2, 1), date(2024, 2, 29), date(2024, 3, 1)]
        ids = [uuid4() for _ in dates]
        bills = [
            {
                "id": entry_id,
                "book_id": shared_book,
                "created_by": owner,
                "type": "expense",
                "category_id": category_id,
                "amount": 1234,
                "date": day,
                "account": "微信",
            }
            for entry_id, day in zip(ids, dates, strict=True)
        ]
        async with api.sessions() as session:
            await session.execute(
                insert(BookCategory).values(
                    id=category_id,
                    book_id=shared_book,
                    type="expense",
                    name="家庭旧分类",
                    is_deleted=True,
                )
            )
            await session.execute(
                insert(LedgerEntry),
                [
                    *bills,
                    {**bills[1], "id": uuid4(), "is_deleted": True},
                    {**bills[1], "id": uuid4(), "book_id": personal_book, "category_id": "food"},
                ],
            )
            await session.commit()

        async def export(book, month, user=None):
            return await api.client.get(
                f"/api/v1/books/{book}/bill-export",
                params={"month": month},
                headers={"Authorization": f"Bearer {user}"} if user else {},
            )

        response = await export(shared_book, "2024-02", "user-1")
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        data = response.json()
        assert data["book"]["id"] == str(shared_book)
        assert {m["userId"] for m in data["book"]["members"]} == {str(owner), str(member)}
        assert [row["id"] for row in data["entries"]] == [str(ids[1]), str(ids[2])]
        assert all(row["createdBy"] == str(owner) for row in data["entries"])
        assert [(row["name"], row["isDeleted"]) for row in data["customCategories"]] == [
            ("家庭旧分类", True)
        ]
        empty = await export(shared_book, "2024-04", "user-0")
        assert empty.status_code == 200 and empty.json()["entries"] == []
        assert empty.json()["customCategories"] == []
        assert (await export(shared_book, "2024-13", "user-0")).status_code == 422
        assert (await export(shared_book, "2024-02")).status_code == 401
        assert (await export(shared_book, "2024-02", "user-2")).status_code == 404
        assert (await export(other_book, "2024-02", "user-0")).status_code == 404

        async with api.sessions() as session:
            await session.execute(
                update(BookMember)
                .where(BookMember.book_id == shared_book, BookMember.user_id == member)
                .values(status="removed")
            )
            await session.commit()
        assert (await export(shared_book, "2024-02", "user-1")).status_code == 404
