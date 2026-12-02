import { utils, writeXLSX } from 'xlsx'
import type { Book, Entry } from '@/common/types'
import { entryAuthor } from '@/common/services/shared-books'

declare const wx: { env: { USER_DATA_PATH: string } }

export function createBillWorkbook(
  entries: readonly Entry[],
  book: Book,
  month: string,
  categoryName: (id: string) => string,
): ArrayBuffer | undefined {
  const monthlyEntries = entries.filter(entry => entry.bookId === book.id && entry.date.slice(0, 7) === month)
  if (!monthlyEntries.length) return undefined

  monthlyEntries.sort((a, b) => b.date.localeCompare(a.date) || (b.time || '').localeCompare(a.time || ''))
  const shared = book.kind === 'shared'
  const headers = ['日期', '时间', '类型', '分类', '金额（元）', '账户', '备注']
  if (shared) headers.push('记账人')
  const rows = monthlyEntries.map(entry => [
    entry.date,
    entry.time || '',
    entry.type === 'expense' ? '支出' : '收入',
    categoryName(entry.categoryId),
    { t: 'n', v: entry.amount / 100, z: '0.00' },
    entry.account,
    entry.note,
    ...(shared ? [entryAuthor(book, entry)] : []),
  ])
  const sheet = utils.aoa_to_sheet([headers, ...rows])
  const workbook = utils.book_new()
  utils.book_append_sheet(workbook, sheet, '账单明细')
  return writeXLSX(workbook, { type: 'array', compression: true })
}

export async function openBillWorkbook(data: ArrayBuffer, filename: string): Promise<void> {
  // #ifdef MP-WEIXIN
  const filePath = `${wx.env.USER_DATA_PATH}/${filename}`
  await new Promise<void>((resolve, reject) => uni.getFileSystemManager().writeFile({
    filePath,
    data,
    success: () => resolve(),
    fail: () => reject(new Error('保存 Excel 文件失败，请重试')),
  }))
  await new Promise<void>((resolve, reject) => uni.openDocument({
    filePath,
    fileType: 'xlsx',
    showMenu: true,
    success: () => resolve(),
    fail: () => reject(new Error('打开 Excel 文件失败，请重试')),
  }))
  // #endif

  // #ifdef H5
  const blob = new Blob([data], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  try { link.click() } finally {
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  // #endif
}
