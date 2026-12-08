<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import {
  invitationStatus, useDirectBookInvitations,
  type DirectBookInvitation, type InvitationTarget,
} from '@/common/services/direct-book-invitations'
import { localDate, toast } from '@/common/utils/format'
import { newId } from '@/common/utils/id'
import { useAuthStore } from '@/store/auth'

const props = defineProps<{ bookId: string; bookName: string }>()
const emit = defineEmits<{ close: [] }>()
const auth = useAuthStore()
const invitations = useDirectBookInvitations()
const handle = ref('')
const target = ref<InvitationTarget>()
const message = ref('')
const sentError = ref('')
const sent = ref<DirectBookInvitation[]>([])
const cursor = ref<string | null>(null)
const reading = ref(false)
const working = ref('')
const busy = computed(() => reading.value || !!working.value)
let requestId = ''

function clearTarget() {
  target.value = undefined
  message.value = ''
  requestId = ''
}

async function readSent(more = false) {
  if (!auth.user || busy.value || (more && !cursor.value)) return
  sentError.value = ''
  reading.value = true
  try {
    const page = await invitations.sent(props.bookId, more ? cursor.value || undefined : undefined)
    if (!page) return
    sent.value = more ? [...sent.value, ...page.items] : page.items
    cursor.value = page.nextCursor
  } catch (cause) {
    sentError.value = cause instanceof Error ? cause.message : '已发邀请读取失败，请重试'
  } finally { reading.value = false }
}
watch(() => auth.user?.id, () => {
  sent.value = []
  cursor.value = null
  sentError.value = ''
  handle.value = ''
  clearTarget()
  void readSent()
}, { immediate: true })

async function search() {
  if (busy.value) return
  clearTarget()
  working.value = 'search'
  try { target.value = await invitations.lookup(props.bookId, handle.value) }
  catch (cause) { message.value = cause instanceof Error ? cause.message : '查找用户失败，请重试' }
  finally { working.value = '' }
}

async function send() {
  if (!target.value || busy.value) return
  message.value = ''
  working.value = 'send'
  requestId ||= newId()
  try {
    const item = await invitations.send(props.bookId, target.value, requestId)
    if (!item) return
    sent.value = [item, ...sent.value.filter(invite => invite.id !== item.id)]
    handle.value = ''
    clearTarget()
    toast(item.status === 'pending' ? '邀请已发送' : invitationStatus[item.status])
  } catch (cause) {
    message.value = cause instanceof Error ? cause.message : '发送邀请失败，请重试'
  } finally { working.value = '' }
}

async function revoke(id: string) {
  if (busy.value) return
  sentError.value = ''
  working.value = id
  try {
    const item = await invitations.revoke(props.bookId, id)
    if (item) sent.value = sent.value.map(invite => invite.id === id ? item : invite)
  } catch (cause) {
    sentError.value = cause instanceof Error ? cause.message : '撤销邀请失败，请重试'
  } finally { working.value = '' }
}

function openLogin() {
  uni.navigateTo({ url: '/pages/login/index?redirect=%2Fpages%2Fshared-books%2Findex' })
}
</script>

<template>
  <view class="sheet-mask" @tap="!working && emit('close')">
    <view class="sheet direct-invite-sheet" @tap.stop>
      <view class="sheet-handle" />
      <view class="between">
        <text class="sheet-title">邀请家人一起记账</text>
        <button class="icon-button" aria-label="关闭邀请" :disabled="!!working" @tap="emit('close')"><AppIcon name="close" :size="32" /></button>
      </view>

      <template v-if="auth.user">
        <text class="invite-copy">输入对方的完整墨记号。对方同意后才会加入「{{ bookName }}」。</text>
        <view class="search-row">
          <input v-model="handle" class="sheet-input handle-input" placeholder="输入完整墨记号" aria-label="完整墨记号" :maxlength="30" :disabled="busy" confirm-type="search" @input="clearTarget" @confirm="search" />
          <button class="primary-button search-invite" :disabled="busy || !handle.trim()" :loading="working === 'search'" @tap="search">查找</button>
        </view>
        <view v-if="target" class="target-card">
          <view class="person"><text>{{ target.nickname || '墨记用户' }}</text><text class="invite-copy">{{ target.accountHandle }}</text></view>
          <button class="primary-button send-invite" :disabled="busy" :loading="working === 'send'" @tap="send">发送邀请</button>
        </view>
        <text v-if="message" class="invite-error" role="alert">{{ message }}</text>

        <view class="between sent-heading">
          <text>已发邀请</text>
          <button class="text-button refresh-invites" :disabled="busy" @tap="readSent()">刷新</button>
        </view>
        <scroll-view v-if="sent.length" scroll-y class="sent-invites">
          <view v-for="item in sent" :key="item.id" class="sent-row">
            <view class="person">
              <text>{{ item.recipientName }}</text>
              <text class="invite-copy">{{ item.recipientHandle }}</text>
              <text class="invite-copy">{{ invitationStatus[item.status] }}{{ item.status === 'pending' ? ` · 有效至 ${localDate(new Date(item.expiresAt))}` : '' }}</text>
            </view>
            <button v-if="item.status === 'pending'" class="text-button revoke-invite" :disabled="busy" @tap="revoke(item.id)">撤销</button>
          </view>
        </scroll-view>
        <text v-if="sentError" class="invite-error" role="alert">{{ sentError }}</text>
        <text v-else-if="reading" class="invite-copy">正在读取邀请…</text>
        <text v-else-if="!sent.length" class="invite-copy">还没有发出的邀请</text>
        <button v-if="cursor" class="text-button" :disabled="busy" @tap="readSent(true)">查看更多</button>
      </template>
      <template v-else>
        <text class="invite-copy login-copy">微信登录后，可在云端家庭账本按墨记号发出邀请。</text>
        <button class="primary-button" @tap="openLogin">微信登录</button>
      </template>
    </view>
  </view>
</template>

<style scoped>
.direct-invite-sheet { max-height: 88vh; overflow-y: auto; }
.invite-copy { display: block; color: #557267; font-size: 24rpx; line-height: 1.6; overflow-wrap: anywhere; }
.search-row { display: flex; align-items: center; gap: 14rpx; margin: 18rpx 0; }
.handle-input { flex: 1; min-width: 0; height: 84rpx; margin: 0; }
button.search-invite, button.send-invite { flex-shrink: 0; height: 84rpx; padding: 0 24rpx; font-size: 25rpx; }
button.primary-button[disabled] { background: #e8efea; color: #60756a; }
.target-card, .sent-row { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; }
.target-card { padding: 16rpx; border-radius: 18rpx; background: #edf4ef; }
.person { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.invite-error { display: block; color: #9b4c38; margin: 12rpx 0; font-size: 24rpx; }
.sent-heading { margin: 24rpx 0 8rpx; font-size: 27rpx; font-weight: 600; }
.sent-invites { max-height: 29vh; }
.sent-row { padding: 14rpx 0; border-bottom: 1rpx solid #e5ede7; font-size: 25rpx; }
button.refresh-invites, button.revoke-invite { min-height: 64rpx; }
button.revoke-invite { color: #874d3d; }
.login-copy { margin: 14rpx 0 24rpx; }
</style>
