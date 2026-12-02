<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onShow, onShareAppMessage } from '@dcloudio/uni-app'
import TopBar from '@/components/TopBar.vue'
import CloudStatus from '@/components/CloudStatus.vue'
import { useLedgerStore } from '@/store/ledger'
import { useBudgetStore } from '@/store/budget'
import { canWriteBook } from '@/common/services/shared-books'
import { cents, fromBudgetForm, toBudgetForm, newBudgetItem } from '@/common/services/budget-editor'
import type { BudgetItemForm } from '@/common/services/budget-editor'
import { isUngroupedBudget, previousBudgetMonth, UNGROUPED_BUDGET_NAME } from '@/common/services/monthly-budget'
import type { BudgetPlan } from '@/common/types/budget'
import { localDate, money, toast } from '@/common/utils/format'
import { newId } from '@/common/utils/id'
import { appShare } from '@/common/services/share'

onShareAppMessage(appShare)

const ledger = useLedgerStore(), budget = useBudgetStore()
ledger.hydrate()
const form = ref(toBudgetForm(null)), ready = ref(false), dirty = ref(false), busy = ref(false), message = ref('')
const ungroupedIds = ref<string[]>([])
const movingItemId = ref('')
const editable = computed(() => canWriteBook(ledger.activeBook) && ledger.selectedMonth >= localDate().slice(0, 7))
const locked = computed(() => !editable.value || !ready.value || busy.value || budget.writing || budget.retryAvailable)
const namedGroups = computed(() => form.value.groups.filter(group => !ungroupedIds.value.includes(group.id)))
const groupChoices = computed(() => [{ id: '', name: '独立预算' }, ...namedGroups.value])
const movingItem = computed(() => form.value.items.find(item => item.id === movingItemId.value))
const currentGroupId = computed(() => movingItem.value && !ungroupedIds.value.includes(movingItem.value.groupId) ? movingItem.value.groupId : '')
const independentItems = computed(() => form.value.items.filter(item => ungroupedIds.value.includes(item.groupId)))
const sections = computed(() => [
  { id: '', group: null, items: independentItems.value },
  ...namedGroups.value.map(group => ({ id: group.id, group, items: form.value.items.filter(item => item.groupId === group.id) })),
])
const total = computed(() => expenseTotal(form.value.items))
let generation = 0

function expenseTotal(items: BudgetItemForm[]): number {
  return items.reduce((total, item) => {
    if (item.kind !== 'expense') return total
    try { return total + cents(item.amount) } catch { return total }
  }, 0)
}
function loadForm(plan: BudgetPlan | null) {
  movingItemId.value = ''
  form.value = toBudgetForm(plan)
  ungroupedIds.value = form.value.groups.filter(isUngroupedBudget).map(group => group.id)
  form.value.income ||= '0'
}
function fill() {
  loadForm(budget.month?.plan || null)
  dirty.value = false
}
function touch() { dirty.value = true; message.value = '' }
async function reload() {
  const current = ++generation
  ready.value = false; busy.value = true; message.value = ''
  try {
    if (ledger.accountId && !await ledger.refreshCloud()) { message.value = ledger.syncError || '请连接云端账本后重试'; return }
    if (current !== generation || !await budget.load() || current !== generation) return
    fill(); ready.value = true
  } finally { if (current === generation) busy.value = false }
}
onShow(() => { if (!dirty.value && !budget.retryAvailable) void reload() })
watch(() => [ledger.accountId, ledger.activeBookId, ledger.selectedMonth], () => { generation++; dirty.value = false; void reload() }, { flush: 'post' })
async function discard() {
  if (!dirty.value) return true
  return new Promise<boolean>(resolve => uni.showModal({ title: '放弃未保存的修改？', content: '切换后将重新读取所选月份的预算。', confirmText: '放弃修改', success: r => resolve(r.confirm) }))
}
async function selectMonth(value: string) { if (!busy.value && !budget.writing && !budget.retryAvailable && await discard()) ledger.selectedMonth = value }
async function selectBook(event: { detail: { value: string | number } }) { if (!busy.value && !budget.writing && !budget.retryAvailable && await discard()) ledger.selectBook(ledger.books[Number(event.detail.value)].id) }
async function copyPrevious() {
  if (locked.value) return
  const previous = previousBudgetMonth(ledger.selectedMonth)
  if (!previous) return toast('没有可沿用的上一个月')
  if (dirty.value && !await discard()) return
  busy.value = true; message.value = ''; const current = generation
  try {
    const value = await budget.query('monthly', previous)
    if (current !== generation || !value) return
    if (!value.plan) { message.value = `${previous} 尚未设置预算，可以手动添加本月项目。`; return }
    loadForm(value.plan); touch()
    message.value = `已填入 ${previous} 的预算项目和额度，保存后生效；本月消费单独累计。`
  } finally { if (current === generation) busy.value = false }
}
function independentGroupId(): string | undefined {
  const existing = form.value.groups.find(group => ungroupedIds.value.includes(group.id))
  if (existing) return existing.id
  if (form.value.groups.length >= 20) { toast('每月最多 20 个分组，请将项目加入已有分组'); return }
  const id = newId()
  form.value.groups.push({ id, name: UNGROUPED_BUDGET_NAME })
  ungroupedIds.value.push(id)
  return id
}
function add(groupId = '') {
  if (locked.value) return
  if (form.value.items.length >= 200) return toast('最多 200 个项目')
  const target = groupId || independentGroupId()
  if (!target) return
  form.value.items.push(newBudgetItem(target, localDate()))
  touch()
}
function addGroup() {
  if (locked.value) return
  const groups = groupsForSave()
  if (groups.length >= 20) return toast('当前月份的分组已满')
  form.value.groups = groups
  form.value.groups.push({ id: newId(), name: '' })
  touch()
}
function move(groupId: string) {
  const item = movingItem.value
  if (locked.value || !item) return
  const previousGroupId = currentGroupId.value
  movingItemId.value = ''
  if (groupId === previousGroupId) return
  const target = groupId || independentGroupId()
  if (!target) return
  item.groupId = target
  touch()
}
function removeGroup(groupId: string) {
  if (locked.value) return
  const current = generation
  uni.showModal({
    title: '删除此预算分组？',
    content: '保存后会删除分组和其中的子预算，相关消费改为未关联预算，原账单会保留。',
    confirmText: '删除分组',
    confirmColor: '#9b4c38',
    success: result => {
      if (!result.confirm || locked.value || current !== generation) return
      form.value.groups = form.value.groups.filter(group => group.id !== groupId)
      form.value.items = form.value.items.filter(item => item.groupId !== groupId)
      touch()
    },
    fail: () => toast('删除确认弹窗未打开，请重试'),
  })
}
function remove(id: string) {
  if (locked.value) return
  const current = generation
  uni.showModal({ title: '删除此预算项目？', content: '保存本月预算后生效。相关消费会转为未关联预算，原账单和其他月份的预算保留。', confirmText: '删除项目', confirmColor: '#9b4c38', success: r => {
    if (r.confirm && !locked.value && current === generation) { form.value.items = form.value.items.filter(i => i.id !== id); touch() }
  } })
}
async function deleteMonth() {
  if (locked.value || budget.month?.state !== 'confirmed') return
  const current = generation, month = ledger.selectedMonth, version = budget.month.version
  const confirmed = await new Promise<boolean>(resolve => uni.showModal({
    title: `删除 ${month} 的预算？`,
    content: '本月所有预算项目将删除，相关消费转为未关联预算，原账单和其他月份会保留。未保存的修改也会放弃。',
    confirmText: '确认删除',
    confirmColor: '#9b4c38',
    success: result => resolve(result.confirm),
    fail: () => {
      toast('删除确认弹窗未打开，请重试')
      resolve(false)
    },
  }))
  if (!confirmed || locked.value || current !== generation) return
  busy.value = true; message.value = ''
  try {
    if (await budget.write('deleteMonthly', month, { requestId: newId(), version }) && current === generation) { dirty.value = false; toast('本月预算已删除'); if (!budget.refreshError) fill() }
  } finally { if (current === generation) busy.value = false }
}
function groupsForSave() {
  const itemGroupIds = new Set(form.value.items.map(item => item.groupId))
  return form.value.groups.filter(group => !ungroupedIds.value.includes(group.id) || itemGroupIds.has(group.id))
}
async function save() {
  if (locked.value) return
  message.value = ''
  try {
    if (namedGroups.value.some(group => group.name.trim() === UNGROUPED_BUDGET_NAME)) {
      throw new Error('请给分组填写具体名称，例如餐饮或交通')
    }
    const plan = fromBudgetForm({ ...form.value, groups: groupsForSave() })
    busy.value = true; const current = generation
    const result = await budget.write('saveMonthly', ledger.selectedMonth, { requestId: newId(), version: budget.month?.version || 0, plan })
    if (result && current === generation) { dirty.value = false; toast('本月预算已保存'); if (!budget.refreshError) fill() }
  } catch (cause) { message.value = cause instanceof Error ? cause.message : '请检查预算内容' }
  finally { busy.value = false }
}
async function retry() {
  if (busy.value) return
  busy.value = true; const current = generation, deleting = budget.pendingMethod === 'deleteMonthly'
  try { if (await budget.retry() && current === generation) { dirty.value = false; toast(deleting ? '本月预算已删除' : '本月预算已保存'); if (!budget.refreshError) { fill(); ready.value = true } } }
  finally { if (current === generation) busy.value = false }
}
async function reset() { if (!busy.value && !budget.writing && await discard()) await reload() }
</script>

<template>
  <view class="page monthly-editor">
    <TopBar title="设置月预算" subtitle="这个月，每一项准备花多少。" back />
    <CloudStatus />
    <view class="context-row">
      <picker :range="ledger.books" range-key="name" :disabled="busy || budget.writing || budget.retryAvailable" @change="selectBook"><text>{{ ledger.activeBook.name }} ▾</text></picker>
      <picker mode="date" fields="month" :value="ledger.selectedMonth" start="2000-01" end="2100-12" :disabled="busy || budget.writing || budget.retryAvailable" @change="selectMonth($event.detail.value)"><text>{{ ledger.selectedMonth }} ▾</text></picker>
    </view>
    <text v-if="editable" class="hint">{{ ledger.activeBook.kind === 'shared' ? '所有有效家庭成员均可创建、修改和删除本月预算。' : '预算按月保存，可以新增、修改或删除项目。' }}</text>
    <text v-if="!ledger.accountId" class="hint">当前为本地体验，登录后不会自动上传。</text>
    <text v-if="!editable" class="hint">{{ ledger.selectedMonth < localDate().slice(0, 7) ? '历史月份保留当时预算，仅可查看。' : '只有有效账本成员可以修改预算。' }}</text>
    <view v-if="message || budget.error || budget.refreshError" class="message" role="alert">{{ message || budget.error || budget.refreshError }}</view>
    <view v-if="budget.retryAvailable" class="message"><text>上次保存结果尚未确认，请重试原请求。</text><button :disabled="busy || budget.writing" @tap="retry">重试保存</button></view>
    <button v-else-if="budget.error || budget.refreshError" class="text-button" :disabled="busy || budget.writing" @tap="reset">重新读取预算</button>
    <text v-if="!ready" class="hint">正在读取预算…</text>
    <view v-if="ready">
      <button class="copy-button" :disabled="locked" @tap="copyPrevious">沿用上月预算</button>
      <view class="budget-total"><text>本月支出预算合计</text><text>¥{{ money(total) }}</text></view>
      <view v-if="editable" class="budget-actions">
        <button class="add-button" :disabled="locked" @tap="add()">＋ 添加独立预算</button>
        <button class="add-button" :disabled="locked" @tap="addGroup">＋ 添加分组</button>
      </view>
      <text v-if="!form.groups.length && !form.items.length" class="empty">可以先添加一项预算，或建一个分组来整理子预算。</text>
      <view v-for="section in sections" :key="section.id">
        <view v-if="section.group || section.items.length" class="budget-section" :class="{ grouped: !!section.group }">
          <view v-if="section.group" class="group-header">
            <view class="group-fields">
              <input v-model="section.group.name" placeholder="分组名称，如餐饮" maxlength="24" :disabled="locked" aria-label="预算分组名称" @input="touch" />
              <text class="group-amount">合计 ¥{{ money(expenseTotal(section.items)) }}</text>
            </view>
            <view v-if="editable" class="group-footer">
              <button class="delete-group" :disabled="locked" @tap="removeGroup(section.id)">删除分组</button>
            </view>
          </view>
          <text v-else class="section-label">独立预算</text>
          <view class="item-list">
            <view v-for="item in section.items" :key="item.id" class="budget-row">
              <view class="item-fields">
                <input v-model="item.name" :placeholder="section.group ? '子预算名称' : '预算项目名称'" maxlength="24" :disabled="locked" aria-label="预算项目名称" @input="touch" />
                <view class="amount-field">
                  <text>¥</text>
                  <input v-model="item.amount" class="amount" type="digit" placeholder="0.00" maxlength="10" :disabled="locked" :aria-label="`${item.name || '项目'}本月额度（元）`" @input="touch" />
                </view>
              </view>
              <view v-if="editable || item.kind !== 'expense'" class="row-foot">
                <text v-if="item.kind !== 'expense'" class="hint">{{ item.kind === 'reserve' ? '预留项目' : '储蓄项目' }}</text>
                <button v-if="editable && namedGroups.length" class="move-item" :disabled="locked" @tap="movingItemId = item.id">调整归属</button>
                <button v-if="editable" :disabled="locked" :aria-label="`删除${item.name || '项目'}`" @tap="remove(item.id)">删除</button>
              </view>
            </view>
          </view>
          <button v-if="section.group && editable" class="add-child" :disabled="locked" @tap="add(section.id)">＋ 添加子预算</button>
        </view>
      </view>
      <text class="hint">本次修改只影响 {{ ledger.selectedMonth }}。下个月可选择沿用，也可以重新设置。</text>
      <button class="primary" :disabled="locked" :loading="budget.writing" @tap="save">保存本月预算</button>
      <button v-if="budget.month?.state === 'confirmed' && editable" class="delete-month" :disabled="locked" @tap="deleteMonth">删除本月全部预算</button>
    </view>
    <view v-if="movingItem && !locked" class="sheet-mask" @tap="movingItemId = ''">
      <view class="sheet" @tap.stop>
        <view class="sheet-handle" />
        <view class="between">
          <text class="sheet-title">调整预算归属</text>
          <button class="move-close" @tap="movingItemId = ''">取消</button>
        </view>
        <scroll-view scroll-y class="group-options" :style="{ height: `${Math.min(groupChoices.length * 88, 500)}rpx` }">
          <button v-for="choice in groupChoices" :key="choice.id" class="group-choice" @tap="move(choice.id)">
            <text>{{ choice.name.trim() || '未命名分组' }}</text>
            <text v-if="choice.id === currentGroupId" class="current-choice">当前归属</text>
          </button>
        </scroll-view>
      </view>
    </view>
  </view>
</template>

<style scoped lang="scss">
.monthly-editor { padding-bottom: calc(50rpx + env(safe-area-inset-bottom)); }
.context-row,.item-fields,.group-fields,.row-foot { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; }
.context-row { margin: 12rpx 0 24rpx; font-size: 26rpx; }
.hint { display: block; font-size: 23rpx; color: #71877a; line-height: 1.8; margin: 14rpx 0; }
.copy-button,.add-button,.add-child { color: #285e4e; font-size: 26rpx; padding: 24rpx 0; text-align: left; }
.copy-button { border-bottom: 1rpx solid #dce5df; }
.budget-total { padding: 30rpx 0; }.budget-total text { display: block; font-size: 25rpx; }.budget-total text:last-child { font-size: 42rpx; margin-top: 12rpx; }
.budget-actions { display: flex; flex-wrap: wrap; gap: 12rpx; }
.budget-actions button { flex: 1 1 auto; width: auto; text-align: center; background: #e5efe8; border-radius: 14rpx; padding: 20rpx 12rpx; }
.budget-section { margin-top: 24rpx; }
.section-label { display: block; padding: 12rpx 0; font-size: 27rpx; font-weight: 600; }
.group-header { padding: 12rpx 20rpx 4rpx; border-radius: 14rpx; background: #e5efe8; }
.group-fields input, .item-fields input { flex: 1 1 0; min-width: 0; height: 64rpx; font-size: 28rpx; }
.group-fields input { font-weight: 600; }
.group-amount { flex: 0 1 48%; font-size: 23rpx; text-align: right; color: #285e4e; overflow-wrap: anywhere; }
.grouped .item-list { margin-left: 16rpx; padding-left: 18rpx; border-left: 3rpx solid #cfdfd4; }
.budget-row { padding: 14rpx 0 8rpx; border-bottom: 1rpx solid #dce5df; }
.amount-field { flex: 0 1 36%; min-width: 0; display: flex; align-items: center; gap: 6rpx; color: #285e4e; }
.item-fields .amount { text-align: right; }
.row-foot,.group-footer { display: flex; justify-content: flex-end; }
.row-foot .hint { margin: 4rpx auto 4rpx 0; }
.delete-group,.row-foot button { width: auto; margin: 0 0 0 auto; padding: 12rpx 0; font-size: 23rpx; }
.delete-group,.row-foot button { color: #9b4c38; }
.row-foot .move-item { color: #285e4e; }
.row-foot .move-item + button { margin-left: 8rpx; }
.group-options { max-height: 44vh; margin-top: 12rpx; }
.group-choice { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; width: 100%; padding: 22rpx 0; border-bottom: 1rpx solid #dce5df; text-align: left; font-size: 28rpx; }
.current-choice,.move-close { width: auto; flex-shrink: 0; margin: 0; color: #3f6456; font-size: 23rpx; }
.move-close { padding: 14rpx 0 14rpx 14rpx; }
.add-child { padding-left: 35rpx; }
.primary { color: #fff; background: #285e4e; padding: 26rpx; border-radius: 14rpx; font-size: 28rpx; margin-top: 28rpx; }
.delete-month { margin-top: 22rpx; padding: 24rpx; color: #9b4c38; font-size: 25rpx; }
.message { padding: 24rpx; background: #edf2ee; font-size: 25rpx; line-height: 1.8; border-radius: 12rpx; margin: 20rpx 0; }.message button,.text-button { color: #285e4e; padding: 20rpx 0; text-align: left; }.empty { display: block; font-size: 26rpx; color: #71877a; padding: 35rpx 0; }button[disabled] { opacity: .5; }
</style>
