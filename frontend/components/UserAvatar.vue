<script setup lang="ts">
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{ src?: string | null; size?: number }>(), { size: 112 })
</script>

<template>
  <view class="user-avatar" :style="{ width: `${size}rpx`, height: `${size}rpx` }">
    <view v-if="src" class="user-avatar-photo" :style="{ backgroundImage: `url(${src})` }" />
    <AppIcon v-else name="leaf" :size="Math.round(size / 2)" />
  </view>
</template>

<style scoped>
.user-avatar { display: flex; align-items: center; justify-content: center; flex-shrink: 0; border-radius: 34%; background: #deece1; overflow: hidden; }
.user-avatar-photo { width: 100%; height: 100%; background-position: center; background-size: cover; }
</style>
