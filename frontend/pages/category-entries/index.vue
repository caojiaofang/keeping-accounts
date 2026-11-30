<script setup lang="ts">
import { onLoad, onPullDownRefresh, onShareAppMessage, onShow } from '@dcloudio/uni-app'
import { computed, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import CloudStatus from '@/components/CloudStatus.vue'
import EntryList from '@/components/EntryList.vue'
import TopBar from '@/components/TopBar.vue'
import { appShare } from '@/common/services/share'
import type { EntryType } from '@/common/types'
import { money, monthLabel } from '@/common/utils/format'
import { useLedgerStore } from '@/store/ledger'

const store = useLedgerStore()
store.hydrate()

const scope = ref<{ accountId: string | null; bookId: string; month: string; type: EntryType; categoryId: string }>()
onLoad(options => {
  const { bookId, month, type, categoryId } = options || {}
  if (!bookId || !month || !/^\d{4}-(0[1-9]|1[0-2])$/.test(month) || (type !== 'expense' && type !== 'income') || !categoryId) return
  scope.value = { accountId: store.accountId, bookId, month, type, categoryId }
})
onShow(() => { void store.refreshCloud() })
onPullDownRefresh(async () => { try { await store.refreshCloud() } finally { uni.stopPullDownRefresh() } })
onShareAppMessage(appShare)

const book = computed(() => {
  const current = scope.value
  if (current && current.accountId === store.accountId) return store.books.find(item => item.id === current.bookId)
})
const category = computed(() => scope.value ? store.categoryOf(scope.value.categoryId) : undefined)
const flowLabel = computed(() => scope.value?.type === 'income' ? '收入' : '支出')
const selectedMonthLabel = computed(() => scope.value ? monthLabel(scope.value.month) : '')
const entries = computed(() => {
  const current = scope.value
  if (!current || !book.value) return []
  return store.entries.filter(entry => entry.bookId === current.bookId && entry.date.startsWith(current.month) && entry.type === current.type && entry.categoryId === current.categoryId)
})
const total = computed(() => entries.value.reduce((sum, entry) => sum + entry.amount, 0))
</script>

<template>
  <view class="page page-plain">
    <TopBar title="分类明细" back />
    <CloudStatus />
    <template v-if="book && category">
      <view class="category-summary panel">
        <view class="summary-heading">
          <view class="category-icon" :style="{ background: category.color }"><AppIcon :name="category.icon" :size="38" /></view>
          <view class="summary-context">
            <text class="category-name">{{ category.name }}</text>
            <text class="small muted">{{ selectedMonthLabel }} · {{ book.name }}</text>
          </view>
        </view>
        <view class="summary-total">
          <text class="small muted">{{ flowLabel }}合计</text>
          <text class="total-amount number">¥{{ money(total) }}</text>
        </view>
      </view>

      <view class="section-head"><text class="section-title">账单列表</text><text class="small muted">{{ entries.length }} 笔</text></view>
      <EntryList v-if="entries.length" :entries="entries" />
      <view v-else class="empty panel">{{ store.syncing ? '正在读取账单…' : `该分类本月暂无${flowLabel}账单` }}</view>
    </template>
    <view v-else class="empty panel">{{ store.syncing ? '正在读取账本…' : '请返回收支统计重新打开分类明细' }}</view>
  </view>
</template>

<style scoped lang="scss">
.category-summary { padding: 26rpx; }
.summary-heading { display: flex; align-items: center; gap: 18rpx; }
.category-icon { width: 72rpx; height: 72rpx; display: flex; align-items: center; justify-content: center; border-radius: 22rpx; flex-shrink: 0; }
.summary-context { min-width: 0; overflow-wrap: anywhere; }
.category-name { display: block; font-size: 31rpx; font-weight: 600; margin-bottom: 4rpx; }
.summary-total { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 12rpx; margin-top: 24rpx; padding-top: 20rpx; border-top: 1rpx solid #edf1ee; }
.total-amount { font-size: 37rpx; font-weight: 500; overflow-wrap: anywhere; }
</style>
