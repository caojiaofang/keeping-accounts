"""只匹配日期、自带范围且没有歧义的简短支出问题。"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.category_catalog import CATEGORIES
from app.schemas.chat_v2 import (
    ChatContextV2,
    CompareArgs,
    CompareCall,
    ComparisonSelection,
    ContextEdit,
    ContextPatch,
    DateRange,
    DateSelection,
    EntryFilter,
    QueryShapeV2,
    SearchArgs,
    SearchCall,
    SummaryArgs,
    SummaryCall,
)
from app.schemas.ledger import EXPENSE_CATEGORIES
from app.services.analysis_v2 import resolve_comparison_range, resolve_date_range

PERIODS = {
    "今天": DateSelection(kind="today"),
    "昨天": DateSelection(kind="yesterday"),
    "本周": DateSelection(kind="this_week"),
    "这周": DateSelection(kind="this_week"),
    "本月": DateSelection(kind="this_month"),
    "这个月": DateSelection(kind="this_month"),
    "这月": DateSelection(kind="this_month"),
    "上月": DateSelection(kind="last_month"),
    "上个月": DateSelection(kind="last_month"),
    "最近七天": DateSelection(kind="last_n_days", days=7),
    "最近7天": DateSelection(kind="last_n_days", days=7),
}
EXPENSE_NAMES = {CATEGORIES[key][0]: key for key in EXPENSE_CATEGORIES}
PERIOD_PATTERN = rf"(?:{'|'.join(PERIODS)}|(?:20\d{{2}}|2100)年(?:1[0-2]|0?[1-9])月)"
CATEGORY_PATTERN = "|".join(re.escape(name) for name in sorted(EXPENSE_NAMES))
TOTAL_QUESTION = re.compile(
    rf"(?P<period>{PERIOD_PATTERN})的?(?:(?P<category>{CATEGORY_PATTERN})(?:分类)?)?"
    r"(?:花了多少|(?:花费|支出)(?:合计|一共)?多少)"
)
GROUP_QUESTION = re.compile(rf"(?P<period>{PERIOD_PATTERN})的花费主要集中在哪(?:里)?")
RANK_QUESTION = re.compile(
    rf"(?P<period>{PERIOD_PATTERN})的?(?:金额最高的[三3]笔支出|前[三3]大支出|最贵的[三3]笔支出)"
)
WEEK_COMPARE = re.compile(
    r"(?:本周|这周)(?:比|和)上周(?:多花(?:了)?多少|少花(?:了)?多少|相比花了多少)"
)
MONTH_EXPLANATION = re.compile(
    r"(?:为什么)?(?:本月|这月|这个月)(?:为什么)?(?:比|和)(?:上月|上个月)(?:相比)?"
    r"(?:多花了?|花得更多|花了更多|多花在哪(?:里)?|差额来自哪里)(?:呢|吗)?"
)
ACCOUNT_QUERY = re.compile(r"(?:那)?只看(微信|支付宝|银行卡|现金)(?:呢)?")
CLEAR_FILTERS = {
    "取消收支类型筛选": "entryType",
    "取消分类筛选": "categoryIds",
    "取消包含备注筛选": "keywords.include",
    "取消排除备注筛选": "keywords.exclude",
    "取消账户筛选": "accounts",
    "取消记账人筛选": "creatorIds",
    "取消金额下限筛选": "amountMin",
    "取消金额上限筛选": "amountMax",
    "取消星期筛选": "weekdays",
    "取消排除账单筛选": "excludedEntryIds",
    "取消比较区间筛选": "previousRange",
}


@dataclass(frozen=True)
class QuickSummary:
    patch: ContextPatch
    shape: QueryShapeV2

    def call(self, context: ChatContextV2) -> SummaryCall | SearchCall | CompareCall:
        filters = context.filters
        if self.shape.mode == "compare" and context.previous_range:
            return CompareCall(
                name="compare_periods",
                arguments=CompareArgs(
                    filters=filters,
                    previous_range=context.previous_range,
                    group_by=self.shape.group_by or "category",
                ),
            )
        if self.shape.mode == "search":
            return SearchCall(
                name="search_entries",
                arguments=SearchArgs(filters=filters, sort=self.shape.sort, limit=self.shape.limit),
            )
        return SummaryCall(
            name="summarize_entries",
            arguments=SummaryArgs(
                filters=filters,
                group_by=self.shape.group_by if self.shape.mode == "summary" else None,
            ),
        )


def quick_summary(
    question: str,
    context: ChatContextV2,
    *,
    today: date,
    max_days: int,
    previous_query: QueryShapeV2 | None = None,
) -> QuickSummary | None:
    question = re.sub(r"\s+", "", question).rstrip("？?。")
    shape = previous_query or QueryShapeV2(mode="compare" if context.previous_range else "summary")
    fields = (
        list(CLEAR_FILTERS.values())
        if question == "清空筛选"
        else ([CLEAR_FILTERS[question]] if question in CLEAR_FILTERS else [])
    )
    if fields:
        if "previousRange" in fields and shape.mode == "compare":
            shape = QueryShapeV2(mode="summary")
        edits = [ContextEdit(field=field, op="clear") for field in fields]
        if question == "清空筛选":
            edits.append(ContextEdit(field="keywords.mode", op="clear"))
        return QuickSummary(ContextPatch(edits=edits), shape)
    if account := ACCOUNT_QUERY.fullmatch(question):
        return QuickSummary(
            ContextPatch(edits=[ContextEdit(field="accounts", op="replace", value=[account[1]])]),
            shape,
        )
    if MONTH_EXPLANATION.fullmatch(question):
        current = resolve_date_range(PERIODS["本月"], today=today, max_days=max_days).date_range
        previous = resolve_comparison_range(
            current,
            ComparisonSelection(kind="previous_month_same_period"),
            today=today,
            max_days=max_days,
        ).date_range
        return QuickSummary(
            ContextPatch(
                reset=True,
                edits=[
                    ContextEdit(field="dateRange", op="replace", value=current),
                    ContextEdit(field="previousRange", op="replace", value=previous),
                    ContextEdit(field="entryType", op="replace", value="expense"),
                ],
            ),
            QueryShapeV2(mode="compare", comparison_examples=True),
        )
    followup = question.startswith("那") or question.endswith("呢")
    if followup:
        question = question.removeprefix("那").removesuffix("呢")
    weekly = WEEK_COMPARE.fullmatch(question)
    ranked = RANK_QUESTION.fullmatch(question)
    grouped = GROUP_QUESTION.fullmatch(question)
    match = ranked or grouped or TOTAL_QUESTION.fullmatch(question)
    if match is None and not weekly:
        return None

    period = "本周" if weekly else match["period"]
    relative = period in {"最近七天", "最近7天"}
    if (
        relative
        and not (followup or ranked)
        and (
            context.previous_range
            or context.filters != EntryFilter(date_range=context.filters.date_range)
        )
    ):
        return None
    selection = PERIODS.get(period)
    if selection is None:
        year, month = period[:-1].split("年")
        selection = DateSelection(kind="month", month=f"{year}-{int(month):02d}")
    dates = resolve_date_range(selection, today=today, max_days=max_days)
    edits = [
        ContextEdit(field="dateRange", op="replace", value=dates.date_range),
        ContextEdit(field="entryType", op="replace", value="expense"),
    ]
    category = match.groupdict().get("category") if match else None
    if category:
        edits.append(
            ContextEdit(field="categoryIds", op="replace", value=[EXPENSE_NAMES[category]])
        )
    if weekly:
        # 周比较按相同星期对齐，例如周一至周三对比上周一至周三。
        previous = DateRange(
            start=dates.date_range.start - timedelta(days=7), end=today - timedelta(days=7)
        )
        edits.append(ContextEdit(field="previousRange", op="replace", value=previous))
    elif followup and context.previous_range:
        edits.append(ContextEdit(field="previousRange", op="clear"))
    if ranked:
        shape = QueryShapeV2(mode="search", sort="amount_desc", limit=3, top_expenses=True)
    elif weekly:
        shape = QueryShapeV2(mode="compare")
    else:
        shape = QueryShapeV2(mode="summary", group_by="category" if grouped else None)
    return QuickSummary(ContextPatch(reset=not followup, edits=edits), shape)
