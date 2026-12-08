/** 普通分享只携带小程序入口，使用固定封面，避免微信截取当前账本画面。 */
export function appShare() {
  return {
    title: '墨记，把日子一笔一笔记好',
    path: '/pages/ledger/index',
    imageUrl: '/static/share-cover.png',
  }
}
