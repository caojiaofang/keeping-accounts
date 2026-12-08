<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onLoad, onShareAppMessage } from '@dcloudio/uni-app'
import { useAuthStore } from '@/store/auth'
import { appShare } from '@/common/services/share'
import { toast } from '@/common/utils/format'

onShareAppMessage(appShare)

const auth = useAuthStore()
const nicknameDraft = ref<string>()
const handleDraft = ref<string>()
const nicknameError = ref('')
const handleError = ref('')
const nickname = computed({
  get: () => nicknameDraft.value ?? auth.displayNickname,
  set: value => { nicknameDraft.value = value; nicknameError.value = '' },
})
const handle = computed({
  get: () => handleDraft.value ?? auth.user?.account_handle ?? '',
  set: value => { handleDraft.value = value; handleError.value = '' },
})
const nicknameChanged = computed(() => nicknameDraft.value !== undefined && nickname.value.trim() !== (auth.user?.nickname ?? ''))
const handleChanged = computed(() => handleDraft.value !== undefined && handle.value.trim() !== (auth.user?.account_handle ?? ''))

onLoad(() => { void auth.bootstrap() })

function openLogin() {
  uni.redirectTo({ url: '/pages/login/index?redirect=%2Fpages%2Faccount-profile%2Findex' })
}

watch(() => auth.user?.id, () => {
  nicknameDraft.value = undefined
  handleDraft.value = undefined
  nicknameError.value = ''
  handleError.value = ''
})

async function saveNickname() {
  const userId = auth.user?.id
  if (auth.busy || !userId || !nicknameChanged.value) return
  nicknameError.value = ''
  try {
    if (!await auth.updateNickname(nickname.value)) return
    nicknameDraft.value = undefined
    toast('昵称已保存')
  } catch (cause) {
    if (auth.user?.id === userId) nicknameError.value = cause instanceof Error ? cause.message : '昵称保存失败，请重试'
  }
}

async function saveHandle() {
  const userId = auth.user?.id
  if (auth.busy || !userId || !handleChanged.value) return
  handleError.value = ''
  try {
    if (!await auth.updateAccountHandle(handle.value)) return
    handleDraft.value = undefined
    toast('墨记号已保存')
  } catch (cause) {
    if (auth.user?.id === userId) handleError.value = cause instanceof Error ? cause.message : '墨记号保存失败，请重试'
  }
}

function copyHandle() {
  const saved = auth.user?.account_handle
  if (saved) uni.setClipboardData({ data: saved, fail: () => toast('复制墨记号失败，请重试') })
}
</script>

<template>
  <view class="account-profile">
    <template v-if="auth.user">
      <view class="panel avatar-panel">
        <view class="avatar-row">
          <view class="avatar-preview">
            <image class="avatar-placeholder" src="/static/icons/leaf.svg" mode="aspectFit" />
            <view v-if="auth.user.avatar_data_url" class="avatar-photo" :style="{ backgroundImage: `url(${auth.user.avatar_data_url})` }" />
          </view>
          <text class="field-label">头像</text>
        </view>
      </view>

      <view class="panel profile-fields">
        <view class="profile-field">
          <view class="field-heading"><text class="field-label">昵称</text></view>
          <input v-model="nickname" class="profile-input" aria-label="昵称" placeholder="输入昵称" :maxlength="12" :disabled="auth.busy" />
          <text v-if="nicknameError" class="field-error" role="alert">{{ nicknameError }}</text>
          <button v-if="nicknameChanged" class="primary-button field-save" :disabled="auth.busy" :loading="auth.savingNickname" @tap="saveNickname">保存昵称</button>
        </view>
        <view class="profile-field">
          <view class="field-heading">
            <text class="field-label">墨记号</text>
            <button v-if="auth.user.account_handle" class="text-button copy-handle" aria-label="复制当前墨记号" @tap="copyHandle">复制</button>
          </view>
          <input v-model="handle" class="profile-input" aria-label="墨记号" placeholder="输入墨记号" :maxlength="30" :disabled="auth.busy" />
          <text v-if="handleError" class="field-error" role="alert">{{ handleError }}</text>
          <text v-else class="field-hint">6–30 位，以英文字母开头，可用字母、数字、下划线和连字符。</text>
          <button v-if="handleChanged" class="primary-button field-save" :disabled="auth.busy" :loading="auth.savingAccountHandle" @tap="saveHandle">保存墨记号</button>
        </view>
      </view>
    </template>
    <view v-else class="panel profile-state" role="status">
      <text>{{ !auth.ready || auth.restoring ? '正在读取个人资料…' : auth.error || '登录后可查看和修改个人资料' }}</text>
      <template v-if="auth.ready && !auth.restoring">
        <button v-if="auth.error" class="text-button retry-profile" @tap="auth.restore()">重新读取</button>
        <button class="primary-button" @tap="openLogin">微信登录</button>
      </template>
    </view>
  </view>
</template>

<style scoped lang="scss">
.account-profile { padding: 24rpx 32rpx calc(36rpx + env(safe-area-inset-bottom)); }
.avatar-panel { padding: 24rpx; margin-bottom: 22rpx; background: #e8f2eb; }
.avatar-row { display: flex; align-items: center; }
.avatar-preview { position: relative; display: flex; align-items: center; justify-content: center; width: 116rpx; height: 116rpx; flex-shrink: 0; margin-right: 20rpx; border-radius: 33rpx; background: #f6fbf7; overflow: hidden; }
.avatar-placeholder { width: 56rpx; height: 56rpx; }
.avatar-photo { position: absolute; inset: 0; background-position: center; background-size: cover; }
.profile-fields { padding: 0 26rpx; }
.profile-field { padding: 12rpx 0 26rpx; }
.profile-field + .profile-field { border-top: 1rpx solid #e6ece7; }
.field-heading { display: flex; align-items: center; justify-content: space-between; min-height: 76rpx; }
.field-label { display: block; font-size: 28rpx; font-weight: 600; }
.profile-input { width: 100%; height: 86rpx; padding: 0 18rpx; border: 1rpx solid #e3ebe5; background: #f4f7f5; border-radius: 16rpx; font-size: 27rpx; }
button.field-save { min-width: 176rpx; height: 80rpx; margin: 16rpx 0 0 auto; padding: 0 20rpx; border-radius: 16rpx; font-size: 25rpx; }
button.primary-button[disabled] { background: #e8efea; color: #60756a; }
button.copy-handle { min-height: 76rpx; padding: 0 12rpx; color: #285e4e; }
.field-error, .field-hint { display: block; margin-top: 12rpx; font-size: 23rpx; line-height: 1.55; }
.field-error { color: #9b4c38; }
.field-hint { color: #557568; }
.profile-state { display: flex; flex-direction: column; gap: 20rpx; padding: 32rpx; color: #557568; }
button.retry-profile { padding: 12rpx 0; }
</style>
