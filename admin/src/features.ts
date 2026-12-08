// 正式环境已支持账号维护。显式设置 false 可兼容尚未升级的管理后端。
export const accountFeaturesEnabled = import.meta.env.DEV || import.meta.env.VITE_ADMIN_ACCOUNT_FEATURES !== 'false'
