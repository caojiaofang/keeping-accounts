<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Book, Category } from '@/common/types'
import type { EntryPageV2, FactRefV2, ResultCardV2, ResultRowV2 } from '@/common/types/chat-v2'
import { cardFacts } from '@/common/services/chat-card'
import { categories } from '@/common/data/categories'
import FactList from './FactList.vue'
const props = defineProps<{
  card: ResultCardV2; facts: FactRefV2[]; book?: Book; interactive: boolean; customCategories?: Category[]
  loadPage?: (cursor?: string) => Promise<EntryPageV2 | undefined>
}>()
defineEmits<{ open: [entryId: string] }>()
const pages = ref<EntryPageV2[]>([])
const loading = ref(false)
const error = ref('')
const cursor = computed(() => pages.value[pages.value.length - 1]?.nextCursor)
const canLoad = computed(() => props.interactive && props.loadPage && props.card.entrySearch && cursor.value !== null)
const totals = computed(() => cardFacts(props.card.factIds, props.facts))
const matchCount = computed(() => totals.value.filter(fact => fact.metric === 'count')
  .reduce((sum, fact) => sum + Number(fact.value), 0))
const rows = computed(() => {
  const entries = new Map<string, { row: ResultRowV2; facts: FactRefV2[] }>()
  for (const page of [{ card: props.card, factRefs: props.facts }, ...pages.value]) {
    for (const row of page.card.rows) {
      if (row.entryId && !entries.has(row.entryId)) {
        entries.set(row.entryId, { row, facts: cardFacts(row.factIds, page.factRefs) })
      }
    }
  }
  return [...entries.values()]
})
let generation = 0
watch(() => [props.card.id, props.card.generatedAt], () => {
  generation++
  pages.value = []
  loading.value = false
  error.value = ''
})

async function loadMore() {
  if (!canLoad.value || loading.value || !props.loadPage) return
  const version = generation
  loading.value = true
  error.value = ''
  try {
    const page = await props.loadPage(cursor.value ?? undefined)
    if (version === generation && page) pages.value.push(page)
  } catch (cause) {
    if (version === generation) {
      error.value = cause instanceof Error ? cause.message : '读取明细失败，请重试'
    }
  } finally {
    if (version === generation) loading.value = false
  }
}

function author(row: ResultRowV2, book?: Book): string {
  return book?.members?.find(member => member.userId === row.creatorId)?.name || '历史记账人'
}
</script>
<template>
  <view>
    <template v-if="card.factIds.length">
      <text class="explanation">以下合计与笔数覆盖全部匹配账单</text><FactList :facts="totals" prominent />
    </template>
    <text class="page-count">本卡展示 {{ rows.length }} 笔<template v-if="card.factIds.length"> · {{ pages.length ? '首次匹配' : '共匹配' }} {{ matchCount }} 笔</template></text>
    <text v-if="pages.length" class="detail">后续明细按当前账单读取，上方合计为查询时的统计。</text>
    <view v-for="{ row, facts: rowFacts } in rows" :key="row.entryId!" class="entry">
      <text class="date">{{ row.date }} {{ row.time || '' }} · {{ row.entryType === 'income' ? '收入' : '支出' }}</text>
      <text class="title" selectable>{{ row.label }}</text><text v-if="row.detail && row.detail !== row.label" class="detail" selectable>{{ row.detail }}</text>
      <text class="detail">{{ [...categories, ...(customCategories || [])].find(category => category.id === row.categoryId)?.name || '历史分类' }} · {{ row.account }}<template v-if="book?.kind === 'shared'"> · {{ author(row, book) }}</template></text>
      <text v-if="row.matchedKeywords?.length" class="match">备注匹配：{{ row.matchedKeywords.join('、') }}</text>
      <FactList :facts="rowFacts" />
      <button class="open-entry" :disabled="!interactive" @tap="$emit('open', row.entryId!)">{{ interactive ? '查看当前账单' : '回答保存后可查看账单' }}</button>
    </view>
    <text v-if="!card.rows.length" class="detail">本卡没有可展示的账单，请结合上方统计与回答说明查看。</text>
    <text v-if="error" class="detail">{{ error }}</text>
    <button v-if="canLoad" class="more-entries" :disabled="loading" @tap="loadMore">{{ loading ? '正在读取明细…' : '加载更多账单' }}</button>
  </view>
</template>
<style scoped>
.explanation, .page-count, .date, .detail, .match { display: block; font-size: 21rpx; line-height: 1.7; color: #687e70; overflow-wrap: anywhere; white-space: pre-wrap; }
.explanation { margin-top: 18rpx; }
.page-count { padding: 8rpx 0 16rpx; }
.entry { border-top: 1rpx solid #dfe8e1; padding: 18rpx 0; }
.title { display: block; font-size: 26rpx; line-height: 1.7; overflow-wrap: anywhere; white-space: pre-wrap; margin: 6rpx 0; }
.match { color: #285e4e; margin-top: 8rpx; }
.open-entry { display: inline-flex; padding: 12rpx 0; color: #285e4e; font-size: 24rpx; text-align: left; }
.open-entry[disabled] { background: transparent; color: #687e70; font-size: 21rpx; }
.more-entries { display: block; margin-top: 14rpx; padding: 16rpx; color: #285e4e; background: #e8f0ea; font-size: 24rpx; border-radius: 14rpx; }
</style>
