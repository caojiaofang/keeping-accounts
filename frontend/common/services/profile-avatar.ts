import { imageDataUrl } from './record-image'

const MAX_AVATAR_BYTES = 640 * 1024
const MAX_AVATAR_BASE64 = Math.ceil(MAX_AVATAR_BYTES / 3) * 4

export function avatarSelectionError(errMsg?: string, errno?: number): string {
  if (errno === 112 || /(?:scope|api).*not declared.*privacy/i.test(errMsg || '')) {
    return '小程序尚未声明头像用途，请联系开发者更新隐私保护指引'
  }
  if (!errMsg || /:\s*ok\s*$|cancel|取消/i.test(errMsg)) return ''
  if (/privacy|隐私/i.test(errMsg)) return '请阅读并同意小程序隐私保护指引后，再更换头像'
  return '暂时无法选择头像，请重试'
}

export function checkAvatarSize(dataUrl: string): string {
  const base64 = dataUrl.split(',', 2)[1] || ''
  const padding = base64.endsWith('==') ? 2 : base64.endsWith('=') ? 1 : 0
  if (!base64 || base64.length > MAX_AVATAR_BASE64 || base64.length * 3 / 4 - padding > MAX_AVATAR_BYTES) {
    throw new Error('头像不能超过 640 KB，请换一张较小的图片')
  }
  return dataUrl
}

function fileSize(path: string): Promise<number> {
  return new Promise((resolve, reject) => uni.getFileSystemManager().getFileInfo({
    filePath: path,
    success: result => resolve(result.size),
    fail: () => reject(new Error('头像读取失败，请重新选择')),
  }))
}

export async function readWechatAvatar(path: string): Promise<string> {
  if (await fileSize(path) > MAX_AVATAR_BYTES) {
    path = await new Promise((resolve, reject) => uni.compressImage({
      src: path, quality: 75, compressedWidth: 640,
      success: result => resolve(result.tempFilePath),
      fail: () => reject(new Error('头像压缩失败，请换一张较小的图片')),
    }))
    if (await fileSize(path) > MAX_AVATAR_BYTES) throw new Error('头像不能超过 640 KB，请换一张较小的图片')
  }
  const base64 = await new Promise<string>((resolve, reject) => uni.getFileSystemManager().readFile({
    filePath: path, encoding: 'base64',
    success: result => resolve(String(result.data)),
    fail: () => reject(new Error('头像读取失败，请重新选择')),
  }))
  return checkAvatarSize(imageDataUrl(base64))
}
