"""从会话账本读取真实月预算和相关支出。"""

import re
from datetime import date, timedelta
from uuid import UUID, uuid4

from app.schemas.chat_v2 import AnswerPreviewV2, DateRange, EntryFilter, ResultRow, Suggestion
from app.services.analysis import yuan
from app.services.budget_execution import BudgetExecutionService, month_bounds
from app.services.budget_funds import safe_amount
from app.services.chat_v2_tools import Bundle, now_ms
from app.services.ledger import LedgerService

MONTH = r"(?P<month>本月|这个月|当前月|上月|上个月|(?:20\d{2}|2100)年(?:1[0-2]|0?[1-9])月)"
PREFIX = r"(?:请)?(?:帮我)?(?:查一下|查查|查|看看|看一下)?(?:我的?|当前账本的?)?"
BALANCE = r"(?:还)?剩(?:下)?多少|用了多少|花了多少|还有多少|超支了?吗|超支多少|是多少|情况"
BUDGET_QUERY = re.compile(
    rf"{PREFIX}{MONTH}的?(?:总?预算(?:{BALANCE})?|(?:还)?剩(?:下)?多少(?:总)?预算"
    r"|还有多少(?:总)?预算)(?:呢|吗)?"
)
UNLINKED_QUERY = re.compile(
    rf"{PREFIX}{MONTH}?的?(?:有哪些|哪些|查看)?(?:支出|账单)?(?:没|没有|未)关联预算"
    r"(?:项目)?(?:的支出|的账单|有哪些)?"
)
PROJECTS_QUERY = re.compile(rf"{PREFIX}{MONTH}的?(?:有哪些预算项目|预算项目有哪些|预算项目)")
PROJECT_QUERY = re.compile(
    rf"{PREFIX}{MONTH}?的?(?P<project>[^？?，。！!、]{{1,72}}?)"
    rf"(?:项目)?预算(?:{BALANCE})(?:呢|吗)?"
)


def _question(text):
    return re.sub(r"\s+", "", text).rstrip("？?。！!")


def is_budget_followup(text):
    question = _question(text)
    if UNLINKED_QUERY.fullmatch(question) or PROJECTS_QUERY.fullmatch(question):
        return True
    project = PROJECT_QUERY.fullmatch(question)
    return bool(project and "年" in (project["month"] or ""))


def _balance(amount, spent):
    balance = f"剩余 {yuan(amount - spent)}" if amount >= spent else f"超支 {yuan(spent - amount)}"
    return f"预算 {yuan(amount)}，已用 {yuan(spent)}，{balance}"


async def _entry_card(service, book_id, month, today, title, *, item_id=None):
    start, end = month_bounds(month)
    if start > today:
        return [], []
    page = await service.entry_page(
        book_id, month=month, item_id=item_id, unlinked_only=item_id is None, through=today, limit=5
    )
    if not page.entries:
        return [], []
    bundle = Bundle(
        "q1", EntryFilter(date_range=DateRange(start=start, end=min(end, today))), now_ms()
    )
    rows = []
    for linked in page.entries:
        entry = linked.entry
        amount = bundle.add(f"e{entry.id.hex}.amount", entry.amount, "cents", "账单金额", "amount")
        rows.append(
            ResultRow(
                label=entry.note or "支出账单",
                fact_ids=[amount],
                entry_id=entry.id,
                date=entry.date,
                entry_type=entry.type,
                category_id=entry.category_id,
                account=entry.account,
                creator_id=entry.created_by,
                time=entry.time,
            )
        )
    note = "仅显示截至今天最近的五笔以内。点击账单可核对或编辑预算关联。"
    return [bundle.card("entries", "entries", title, [], rows, note)], bundle.facts


async def monthly_budget_reply(
    ledger: LedgerService, book_id: UUID, question: str, *, today: date, turn_id: UUID
) -> AnswerPreviewV2 | None:
    question = _question(question)
    overall = BUDGET_QUERY.fullmatch(question)
    unlinked_query = UNLINKED_QUERY.fullmatch(question)
    projects_query = PROJECTS_QUERY.fullmatch(question)
    project_query = PROJECT_QUERY.fullmatch(question) if not overall else None
    match = overall or unlinked_query or projects_query or project_query
    if match is None:
        return None
    month_date = today
    period = match["month"]
    if period in ("上月", "上个月"):
        month_date = today.replace(day=1) - timedelta(days=1)
    elif period and "年" in period:
        year, month_number = period[:-1].split("年")
        month_date = date(int(year), int(month_number), 1)
    month = month_date.isoformat()[:7]
    month_name = f"{month_date.year}年{month_date.month}月"
    label = f"当前账本 · {month_name}"
    service = BudgetExecutionService(ledger)
    budget = await service.read_month(book_id, month, snapshot_only=True)
    expenses = await service.month_expenses(book_id, month)
    spent = safe_amount(sum(expenses.values()))
    unlinked = yuan(safe_amount(expenses.get(None, 0)))
    cards, facts, follow_ups = [], [], []
    items = [item for item in budget.plan.items if item.kind == "expense"] if budget.plan else []
    names = {group.id: group.name for group in budget.plan.groups} if budget.plan else {}

    def name(item):
        group = names.get(item.group_id)
        return f"{group} / {item.name}" if group and group != "本月预算" else item.name

    if unlinked_query:
        answer = f"{label}未关联预算项目的支出共 {unlinked}，已计入当月总支出。"
        cards, facts = await _entry_card(service, book_id, month, today, "未关联预算的账单")
    elif budget.totals is None:
        answer = f"{label}尚未设置月预算。已记支出 {yuan(spent)}，其中未关联预算项目 {unlinked}。"
    elif projects_query:
        rows = [
            f"{name(item)}：{_balance(item.monthly_amount, expenses.get(item.id, 0))}。"
            for item in items[:8]
        ]
        answer = f"{label}有 {len(items)} 个支出预算项目。"
        if rows:
            answer += "\n" + "\n".join(rows)
        if len(items) > 8:
            answer += "\n这里先列前八项，可以继续按项目名称查询。"
    elif project_query:
        target = project_query["project"]
        matches = [
            item for item in items if target in (_question(item.name), _question(name(item)))
        ]
        if len(matches) != 1:
            answer = (
                f"{label}有多个「{target}」项目，可以用“分组 / 项目”指定。"
                if matches
                else f"{label}没有找到「{target}」预算项目，可以先查看本月项目。"
            )
            follow_ups.append(f"{month_name}有哪些预算项目？")
        else:
            item = matches[0]
            balance = _balance(item.monthly_amount, expenses.get(item.id, 0))
            answer = f"{label} · {name(item)}\n{balance}。"
            cards, facts = await _entry_card(
                service, book_id, month, today, "该预算项目的账单", item_id=item.id
            )
    else:
        balance = _balance(budget.totals.expense_amount, spent)
        answer = f"{label}{balance}。已用包含未关联预算项目的支出 {unlinked}。"
        if items:
            most_used = max(items, key=lambda item: (expenses.get(item.id, 0), item.monthly_amount))
            project_name = name(most_used)
            follow_up = f"{month_name}{project_name}预算还剩多少？"
            parsed = PROJECT_QUERY.fullmatch(_question(follow_up))
            if parsed and parsed["project"] == _question(project_name):
                follow_ups.append(follow_up)
            follow_ups.append(f"{month_name}有哪些预算项目？")
    if not unlinked_query and expenses.get(None):
        follow_ups.append(f"{month_name}哪些支出没关联预算？")
    return AnswerPreviewV2(
        answer=answer,
        completeness="complete",
        cards=cards,
        fact_refs=facts,
        suggestions=[
            Suggestion(id=uuid4(), text=text, source_turn_id=turn_id) for text in follow_ups
        ],
    )
