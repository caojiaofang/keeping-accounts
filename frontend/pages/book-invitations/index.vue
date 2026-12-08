<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onLoad, onPullDownRefresh, onShareAppMessage, onShow } from '@dcloudio/uni-app'
import TopBar from '@/components/TopBar.vue'
import AppIcon from '@/components/AppIcon.vue'
import { useAuthStore } from '@/store/auth'
import { useLedgerStore } from '@/store/ledger'
import { ApiError } from '@/common/api/request'
import {
  invitationStatus, useDirectBookInvitations,
  type DirectBookInvitation, type InvitationDecision,
} from '@/common/services/direct-book-invitations'
import { appShare } from '@/common/services/share'
import { localDate, toast } from '@/common/utils/format'
import { appConfig } from '@/common/config'

onShareAppMessage(appShare)
onLoad(() => {
  if (!appConfig.familyCollaborationEnabled) uni.redirectTo({ url: '/pages/books/index' })
})

const auth = useAuthStore()
const ledger = useLedgerStore()
const invitations = useDirectBookInvitations()
const items = ref<DirectBookInvitation[]>([])
const orderedItems = computed(() => [
  ...items.value.filter(item => item.status === 'pending'),
  ...items.value.filter(item => item.status !== 'pending'),
])
const cursor = ref<string | null>(null)
const loading = ref(false)
const busyItem = ref('')
const error = ref('')
let revision = 0

async function load(more = false) {
  if (!appConfig.familyCollaborationEnabled || !auth.user || loading.value || busyItem.value || (more && !cursor.value)) return
  const version = revision
  error.value = ''
  loading.value = true
  try {
    const page = await invitations.inbox(more ? cursor.value || undefined : undefined)
    if (!page || version !== revision) return
    items.value = more ? [...items.value, ...page.items] : page.items
    cursor.value = page.nextCursor
  } catch (cause) {
    if (version === revision) error.value = cause instanceof Error ? cause.message : '账本邀请读取失败，请重试'
  } finally {
    if (version === revision) loading.value = false
  }
}

watch(() => auth.user?.id, () => {
  revision++
  items.value = []
  cursor.value = null
  loading.value = false
  busyItem.value = ''
  error.value = ''
  void load()
})
onShow(async () => {
  if (!appConfig.familyCollaborationEnabled) return
  await auth.bootstrap()
  await load()
})
onPullDownRefresh(async () => { try { await load() } finally { uni.stopPullDownRefresh() } })

async function openBook(bookId: string, version: number) {
  if (!await ledger.refreshCloud() || version !== revision) return
  if (!ledger.books.some(book => book.id === bookId && book.kind === 'shared')) {
    toast('暂时无法打开这个账本，请核对成员身份')
    return
  }
  ledger.selectBook(bookId)
  uni.navigateTo({ url: `/pages/shared-book/index?id=${encodeURIComponent(bookId)}` })
}

async function act(item: DirectBookInvitation, decision?: InvitationDecision) {
  if (busyItem.value || loading.value || !auth.user) return
  const version = revision
  busyItem.value = item.id
  let refresh = false
  try {
    if (!decision) {
      await openBook(item.bookId, version)
      return
    }
    const result = await invitations.respond(item.id, decision)
    if (!result || version !== revision) return
    items.value = items.value.map(invite => invite.id === item.id ? result : invite)
    toast(decision === 'accepted' ? '已加入共同账本' : '已拒绝邀请')
    if (decision === 'accepted') await openBook(result.bookId, version)
  } catch (cause) {
    if (version !== revision) return
    toast(cause instanceof Error ? cause.message : '处理邀请失败，请重试')
    refresh = cause instanceof ApiError && [404, 409, 410].includes(cause.status)
  } finally {
    if (version === revision) {
      busyItem.value = ''
      if (refresh) void load()
    }
  }
}

function openLogin() {
  uni.redirectTo({ url: '/pages/login/index?redirect=%2Fpages%2Fbook-invitations%2Findex' })
}
</script>

<template>
  <view v-if="appConfig.familyCollaborationEnabled" class="page page-plain">
    <TopBar title="收到的账本邀请" back />
    <view v-if="!auth.ready || auth.restoring" class="panel inbox-state">正在读取账号…</view>
    <view v-else-if="!auth.user" class="panel inbox-state">
      <text>{{ auth.error || '登录后可查看发给你的账本邀请' }}</text>
      <button class="primary-button" @tap="openLogin">微信登录</button>
    </view>
    <template v-else>
      <view v-if="error" class="panel inbox-state"><text role="alert">{{ error }}</text><button class="text-button" @tap="load()">重新读取</button></view>
      <view v-else-if="loading && !items.length" class="panel inbox-state">正在读取邀请…</view>
      <view v-else-if="!items.length" class="panel inbox-state"><AppIcon name="home" :size="44" /><text>还没有收到邀请</text></view>

      <view v-for="item in orderedItems" :key="item.id" class="panel inbox-card">
        <view class="between inbox-heading">
          <text class="inbox-book">{{ item.bookName }}</text>
          <text class="inbox-status" :class="{ pending: item.status === 'pending' }">{{ invitationStatus[item.status] }}</text>
        </view>
        <text class="inbox-details">{{ item.inviterName }}邀请你一起记账</text>
        <template v-if="item.status === 'pending'">
          <text class="inbox-permissions">加入后可查看共同收支，并可新增、修改和删除共同账单及月度预算。</text>
          <text class="inbox-details">有效至 {{ localDate(new Date(item.expiresAt)) }}</text>
          <view class="inbox-actions">
            <button class="secondary-button" :disabled="!!busyItem || loading" @tap="act(item, 'declined')">拒绝</button>
            <button class="primary-button" :disabled="!!busyItem || loading" @tap="act(item, 'accepted')">同意加入</button>
          </view>
        </template>
        <button v-else-if="item.status === 'accepted'" class="text-button open-book" :disabled="!!busyItem || loading" @tap="act(item)">查看账本 <AppIcon name="chevron" :size="24" /></button>
      </view>
      <button v-if="cursor" class="text-button" :disabled="loading || !!busyItem" @tap="load(true)">查看更多</button>
    </template>
  </view>
</template>

<style scoped>
.inbox-state { display: flex; flex-direction: column; gap: 18rpx; padding: 28rpx; margin-bottom: 20rpx; color: #557267; }
.inbox-card { padding: 28rpx; margin-bottom: 20rpx; }
.inbox-heading { gap: 16rpx; }
.inbox-book { font-size: 31rpx; font-weight: 600; min-width: 0; overflow-wrap: anywhere; }
.inbox-status { flex-shrink: 0; padding: 6rpx 14rpx; border-radius: 12rpx; background: #edf2ee; color: #557267; font-size: 22rpx; }
.inbox-status.pending { background: #e0eee2; color: #285e4e; }
.inbox-details { display: block; font-size: 24rpx; color: #557267; margin-top: 10rpx; overflow-wrap: anywhere; }
.inbox-permissions { display: block; font-size: 25rpx; padding: 15rpx 0 4rpx; }
.inbox-actions { display: flex; gap: 16rpx; margin-top: 18rpx; }
.inbox-actions button { flex: 1; height: 84rpx; }
.inbox-actions button[disabled] { background: #e8efea; color: #60756a; }
button.open-book { padding: 14rpx 0 0; min-height: 68rpx; }
</style>
