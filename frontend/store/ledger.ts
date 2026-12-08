import { computed, ref, watch } from 'vue'
import { useBudgetStore } from '@/store/budget'
import { defineStore } from 'pinia'
import { categories } from '@/common/data/categories'
import { createDemoEntries, initialBooks } from '@/common/mock/ledger'
import type { Book, BookActivity, BookInvitation, BookCategory, Entry, EntryType } from '@/common/types'
import { localDate, toast } from '@/common/utils/format'
import { canEditEntry, canManageBook, canWriteBook, DEMO_USER_ID, familyExample, newSharedBook, validInvitation, type FamilyExampleMode } from '@/common/services/shared-books'
import { API_BASE_URL, ApiError, apiRequest } from '@/common/api/request'
import { chatStream, chatStreamV2 } from '@/common/api/chat-stream'
import type { ChatStreamEvent } from '@/common/types/chat'
import type { ChatStreamEventV2 } from '@/common/types/chat-v2'
import { newId } from '@/common/utils/id'
import type { AssistantDraft } from '@/common/mock/assistant'
import type { RecordInput, RecordResult } from '@/common/types/record'

const STORAGE_KEY = 'moji-demo-v1'

interface StoredState {
  entries: Entry[]
  books: Book[]
  activeBookId: string
  invitations?: BookInvitation[]
  customCategories?: BookCategory[]
}

export const useLedgerStore = defineStore('ledger', () => {
  const entries = ref<Entry[]>([])
  const customCategories = ref<BookCategory[]>([])
  const books = ref<Book[]>(initialBooks.map(book => ({ ...book })))
  const activeBookId = ref('daily')
  const selectedMonth = ref(localDate().slice(0, 7))
  const storageAvailable = ref(true)
  const invitations = ref<BookInvitation[]>([])
  const accountId = ref<string | null>(null)
  const syncing = ref(false)
  const writing = ref(false)
  const cloudReady = ref(false)
  const syncError = ref('')
  const legacyEntries = ref<Entry[]>([])
  let cloudToken = ''
  let revision = 0
  let syncTask: Promise<boolean> | undefined
  const pendingCreates = new Map<string, string>()
  let initialized = false

  function preferenceKey(name: string): string {
    if (name === 'ledger' && accountId.value) return `moji-cloud-v1:${API_BASE_URL}:${accountId.value}:ledger`
    if (accountId.value) return `moji-user-v1:${accountId.value}:${name}`
    return name === 'ledger' ? STORAGE_KEY : `moji-${name}`
  }

  function switchAccount(userId: string | null, token = ''): void {
    cloudToken = token
    if (initialized && accountId.value === userId) {
      useBudgetStore().connect({ accountId: userId, token, book: activeBook.value, month: selectedMonth.value, ready: cloudReady.value }, () => entries.value)
      return
    }
    useBudgetStore().invalidate()
    revision++
    syncTask = undefined
    syncing.value = false
    writing.value = false
    cloudReady.value = false
    syncError.value = ''
    legacyEntries.value = []
    pendingCreates.clear()
    accountId.value = userId
    entries.value = []
    customCategories.value = []
    books.value = (userId ? initialBooks.slice(0, 1) : initialBooks).map(book => ({ ...book }))
    invitations.value = []
    activeBookId.value = 'daily'
    selectedMonth.value = localDate().slice(0, 7)
    initialized = false
    hydrate()
    if (userId) {
      try {
        const legacy = uni.getStorageSync(`moji-user-v1:${userId}:ledger`) as StoredState | undefined
        if (Array.isArray(legacy?.entries)) legacyEntries.value = legacy.entries
      } catch { /* 原有本机数据仍留在原存储区。 */ }
    }
  }

  const activeBook = computed(() => books.value.find(book => book.id === activeBookId.value) || books.value[0] || initialBooks[0])
  const bookEntries = computed(() => entries.value.filter(entry => entry.bookId === activeBookId.value))
  const monthEntries = computed(() => bookEntries.value.filter(entry => entry.date.startsWith(selectedMonth.value)))
  const expense = computed(() => monthEntries.value.filter(entry => entry.type === 'expense').reduce((sum, entry) => sum + entry.amount, 0))
  const income = computed(() => monthEntries.value.filter(entry => entry.type === 'income').reduce((sum, entry) => sum + entry.amount, 0))
  const balance = computed(() => income.value - expense.value)

  function persist(): void {
    try {
      uni.setStorageSync(preferenceKey('ledger'), { entries: entries.value, books: books.value, activeBookId: activeBookId.value, invitations: invitations.value, customCategories: customCategories.value })
      storageAvailable.value = true
    } catch {
      storageAvailable.value = false
      uni.showToast({ title: accountId.value ? '本机缓存空间不足，请保持联网使用' : '本地空间不足，本次更改仅在当前运行中保留', icon: 'none' })
    }
  }

  function hydrate(): void {
    if (initialized) return
    initialized = true
    try {
      const saved = uni.getStorageSync(preferenceKey('ledger')) as StoredState | undefined
      if (saved && Array.isArray(saved.entries) && Array.isArray(saved.books) && saved.books.length) {
        entries.value = saved.entries
        customCategories.value = Array.isArray(saved.customCategories) ? saved.customCategories : []
        books.value = saved.books
        invitations.value = Array.isArray(saved.invitations) ? saved.invitations : []
        activeBookId.value = saved.books.some(book => book.id === saved.activeBookId) ? saved.activeBookId : saved.books[0].id
        return
      }
    } catch {
      storageAvailable.value = false
    }
    entries.value = accountId.value ? [] : createDemoEntries()
    persist()
  }

  function refreshCloud(): Promise<boolean> {
    if (!accountId.value || !cloudToken || writing.value) return Promise.resolve(false)
    if (syncTask) return syncTask
    const version = revision
    const token = cloudToken
    syncing.value = true
    syncError.value = ''
    let task!: Promise<boolean>
    task = (async () => {
      try {
        const state = await apiRequest<StoredState>('/api/v1/ledger', { token })
        if (version !== revision) return false
        if (!Array.isArray(state.books) || !state.books.length || !Array.isArray(state.entries)) throw new Error('账本响应不完整，请重试')
        customCategories.value = state.customCategories || []
        books.value = state.books
        // 相同账单不替换引用，避免进入页面刷新时重复触发预算失效和网络请求。
        if (JSON.stringify(entries.value) !== JSON.stringify(state.entries)) entries.value = state.entries
        invitations.value = invitations.value.filter(invite => books.value.some(book => book.id === invite.bookId && canManageBook(book)))
        if (!books.value.some(book => book.id === activeBookId.value)) activeBookId.value = books.value[0].id
        cloudReady.value = true
        persist()
        return true
      } catch (cause) {
        if (version === revision) syncError.value = cause instanceof Error ? cause.message : '云端账本读取失败，请重试'
        return false
      } finally {
        if (syncTask === task) { syncing.value = false; syncTask = undefined }
      }
    })()
    syncTask = task
    return task
  }

  async function cloudWrite<T>(action: (token: string) => Promise<T>, apply: (result: T) => void, onValidationError?: (message: string) => void): Promise<boolean> {
    if (writing.value) { toast('正在保存，请稍候'); return false }
    if (!cloudReady.value || !cloudToken) { toast('请先刷新并连接云端账本'); return false }
    const version = ++revision
    syncTask = undefined
    syncing.value = false
    const token = cloudToken
    writing.value = true
    try {
      const result = await action(token)
      if (version !== revision) return false
      apply(result)
      useBudgetStore().ledgerChanged((result as { budgetNotice?: string } | undefined)?.budgetNotice || '')
      syncError.value = ''
      persist()
      return true
    } catch (cause) {
      if (version === revision) {
        syncError.value = cause instanceof Error ? cause.message : '保存失败，请重试'
        if (cause instanceof ApiError && cause.status === 422) onValidationError?.(syncError.value)
        toast(syncError.value)
      }
      return false
    } finally { if (version === revision) writing.value = false }
  }

  async function recognizeDrafts(text: string): Promise<{ drafts: AssistantDraft[]; clarification?: string }> {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    const user = accountId.value
    const result = await apiRequest<{ drafts: AssistantDraft[]; clarification?: string }>('/api/v1/assistant/parse', {
      method: 'POST', token: cloudToken, timeout: 100000, data: { text, bookId: activeBookId.value },
    })
    if (user !== accountId.value) throw new Error('账号已变化，请重新识别')
    return result
  }

  async function recordDrafts(input: RecordInput): Promise<RecordResult> {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    const user = accountId.value
    const book = activeBookId.value
    const token = cloudToken
    const result = await apiRequest<RecordResult>('/api/v1/assistant/record', {
      method: 'POST', token, timeout: 100000, data: { ...input, bookId: book },
    })
    if (user !== accountId.value || book !== activeBookId.value || token !== cloudToken) throw new Error('账号或账本已变化，请重新发送')
    return result
  }

  async function chatRequest<T>(path: string, options: { method?: 'GET' | 'POST'; data?: Record<string, unknown> } = {}): Promise<T> {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    const user = accountId.value
    const book = activeBookId.value, token = cloudToken
    const result = await apiRequest<T>(`/api/v1/assistant${path}`, { ...options, token: cloudToken, timeout: 100000 })
    if (user !== accountId.value || book !== activeBookId.value || token !== cloudToken) throw new Error('账号或账本已变化，请重新打开对话')
    return result
  }

  async function authorizedRead<T>(path: string): Promise<T> {
    if (!accountId.value || !cloudToken) throw new Error('请先微信登录')
    const user = accountId.value
    const result = await apiRequest<T>(path, { token: cloudToken })
    if (user !== accountId.value) throw new Error('账号已变化，请重新读取')
    return result
  }

  async function readEntryReference(id: string, bookId: string): Promise<{ entry: Entry; book: Book }> {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    if (writing.value) throw new Error('正在保存账单，请稍后重新打开')
    if (bookId !== activeBookId.value) throw new Error('账本已变化，请返回当前对话重新打开账单')
    const user = accountId.value, token = cloudToken, version = revision
    // 每次打开都读取鉴权后的最新快照，不能用聊天历史或本机缓存判断可见性。
    const state = await apiRequest<StoredState>('/api/v1/ledger', { token })
    if (user !== accountId.value || token !== cloudToken || bookId !== activeBookId.value || version !== revision) throw new Error('账号或账本状态已变化，请重新打开账单')
    if (!Array.isArray(state.books) || !Array.isArray(state.entries)) throw new Error('账单响应不完整，请重试')
    const book = state.books.find(item => item.id === bookId)
    if (!book || !canWriteBook(book, user)) throw new Error('当前已无法访问这个账本，可能已退出或被移出')
    const entry = state.entries.find(item => item.id === id && item.bookId === bookId)
    if (!entry) throw new Error('这笔账单已删除或移出当前账本；历史回答保留原统计快照')
    customCategories.value = [...customCategories.value.filter(item => item.bookId !== bookId), ...(state.customCategories || []).filter(item => item.bookId === bookId)]
    books.value = books.value.map(item => item.id === bookId ? book : item)
    entries.value = [...entries.value.filter(item => item.id !== id), entry]
    persist()
    return { entry, book }
  }

  async function readBillExport(bookId: string, month: string) {
    if (!accountId.value || !cloudToken) throw new Error('请先登录并连接云端账本')
    if (writing.value) throw new Error('正在保存账单，请稍后重试导出')
    const user = accountId.value, token = cloudToken, version = revision
    const data = await apiRequest<{ book: Book; entries: Entry[]; customCategories: BookCategory[] }>(
      `/api/v1/books/${encodeURIComponent(bookId)}/bill-export?month=${encodeURIComponent(month)}`, { token },
    )
    if (user !== accountId.value || token !== cloudToken || bookId !== activeBookId.value || version !== revision) {
      throw new Error('账号或账本状态已变化，请重新导出')
    }
    if (data?.book?.id !== bookId || !Array.isArray(data.entries) || !Array.isArray(data.customCategories)) {
      throw new Error('账单响应不完整，请重试')
    }
    return data
  }

  function streamChat(path: string, data: Record<string, unknown>, receive: (event: ChatStreamEvent) => void) {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    return chatStream(`/api/v1/assistant${path}`, cloudToken, data, receive)
  }

  function streamChatV2(path: string, data: Record<string, unknown>, receive: (event: ChatStreamEventV2) => void) {
    if (!accountId.value || !cloudToken || !cloudReady.value) throw new Error('请先登录并连接云端账本')
    return chatStreamV2(`/api/v1/assistant/v2${path}`, cloudToken, data, receive)
  }

  function saveEntry(entry: Omit<Entry, 'id' | 'createdAt' | 'createdBy' | 'updatedBy' | 'updatedAt'> & { budgetItemId?: string | null; budgetLinkVersion?: number }, id?: string, requestId?: string, onValidationError?: (message: string) => void): boolean | Promise<boolean> {
    const targetBook = books.value.find(book => book.id === entry.bookId)
    if (!canWriteBook(targetBook)) { toast('你还不是这个账本的成员'); return false }
    const customCategory = customCategories.value.find(item => item.id === entry.categoryId)
    const category = categories.find(item => item.id === entry.categoryId) || customCategory
    const originalCategory = id ? entries.value.find(item => item.id === id) : undefined
    if (!category || category.type !== entry.type || (customCategory && (customCategory.bookId !== entry.bookId || (customCategory.isDeleted && !(originalCategory?.categoryId === category.id && originalCategory.bookId === entry.bookId && originalCategory.type === entry.type))))) { toast('请选择当前账本可用的收支分类'); return false }
    if (!accountId.value && entry.budgetItemId !== undefined) return saveLocalBudget(entry, id, requestId)
    if (accountId.value) {
      const original = id ? entries.value.find(item => item.id === id) : undefined
      if (id && !original) { toast('这笔账单不存在'); return false }
      const key = JSON.stringify(entry)
      const createId = requestId || pendingCreates.get(key) || newId()
      if (!id) pendingCreates.set(key, createId)
      const { version: ignoredVersion, ...input } = entry
      return cloudWrite(token => apiRequest<Entry>(id ? `/api/v1/entries/${id}` : '/api/v1/entries', {
        method: id ? 'PUT' : 'POST', token,
        data: id ? { ...input, version: ignoredVersion ?? original!.version } : { ...input, id: createId },
      }), saved => {
        entries.value = [...entries.value.filter(item => item.id !== saved.id), saved]
        selectedMonth.value = saved.date.slice(0, 7)
        activeBookId.value = saved.bookId
        pendingCreates.delete(key)
      }, onValidationError)
    }
    if (id) {
      const index = entries.value.findIndex(item => item.id === id)
      if (index < 0) { toast('这笔账单不存在'); return false }
      if (!canEditEntry(books.value.find(book => book.id === entries.value[index].bookId), entries.value[index])) { toast('你已无权修改这个账本的账单'); return false }
      if (entry.version !== undefined && entry.version !== (entries.value[index].version || 1)) { toast('账单已变化，请重新读取后修改'); return false }
      if (entries.value[index].bookId !== entry.bookId && (targetBook?.kind === 'shared' || books.value.find(book => book.id === entries.value[index].bookId)?.kind === 'shared')) { toast('家庭账本的账单不能转移到其他账本'); return false }
      entries.value[index] = { ...entries.value[index], ...entry, version: (entries.value[index].version || 1) + 1, createdBy: entries.value[index].createdBy }
    } else {
      entries.value.push({ ...entry, id: requestId || `entry-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, version: 1, createdAt: Date.now(), createdBy: DEMO_USER_ID })
    }
    selectedMonth.value = entry.date.slice(0, 7)
    activeBookId.value = entry.bookId
    persist()
    return true
  }

  async function saveLocalBudget(input: Parameters<typeof saveEntry>[0], id?: string, requestId?: string): Promise<boolean> {
    const { budgetItemId, budgetLinkVersion, ...entry } = input
    const previousEntries = entries.value.map(e => ({ ...e })), previousMonth = selectedMonth.value, previousBook = activeBookId.value
    const targetBook = books.value.find(b => b.id === entry.bookId)!
    const budgetApi = useBudgetStore().apiForBook(targetBook)
    try {
      const original = id ? entries.value.find(e => e.id === id) : undefined
      const current = original ? await useBudgetStore().apiForBook(books.value.find(b => b.id === original.bookId)!).link(original.id) : null
      if ((current?.linkVersion || 0) !== (budgetLinkVersion || 0)) throw new Error('预算关联已变化，请重新打开账单')
      if (budgetItemId) {
        const month = await budgetApi.monthly(entry.date.slice(0, 7))
        if (entry.type !== 'expense' || !month.plan?.items.some(i => i.id === budgetItemId)) throw new Error('请选择账单发生月份的预算项目')
      }
      const createId = requestId || newId()
      if (!await saveEntry(entry, id, createId)) return false
      const savedId = id || createId, latest = await budgetApi.link(savedId)
      const body = { requestId: newId(), entryVersion: latest.entryVersion, linkVersion: latest.linkVersion }
      if (budgetItemId) await budgetApi.setLink(savedId, { ...body, itemId: budgetItemId })
      else await budgetApi.removeLink(savedId, body)
      useBudgetStore().ledgerChanged()
      return true
    } catch (cause) {
      entries.value = previousEntries; selectedMonth.value = previousMonth; activeBookId.value = previousBook; persist()
      toast(cause instanceof Error ? cause.message : '预算关联保存失败'); return false
    }
  }

  function deleteEntry(id: string, expectedVersion?: number): boolean | Promise<boolean> {
    const entry = entries.value.find(item => item.id === id)
    if (!entry) return false
    if (accountId.value) return cloudWrite(token => apiRequest(`/api/v1/entries/${id}?version=${expectedVersion ?? entry.version}`, { method: 'DELETE', token }), () => {
      entries.value = entries.value.filter(item => item.id !== id)
    })
    if (!canEditEntry(books.value.find(book => book.id === entry.bookId), entry)) { toast('你已无权删除这个账本的账单'); return false }
    entries.value = entries.value.filter(entry => entry.id !== id)
    persist()
    return true
  }

  function selectBook(id: string): void {
    activeBookId.value = id
    persist()
  }

  function addBook(name: string, shared = false): string | Promise<string> {
    if (accountId.value) {
      const key = `book:${name}`
      const id = pendingCreates.get(key) || newId()
      pendingCreates.set(key, id)
      let memberName = '创建者'
      try { memberName = String(uni.getStorageSync(preferenceKey('nickname')) || memberName).slice(0, 12) } catch { /* 使用默认称呼。 */ }
      return cloudWrite(token => apiRequest<Book>('/api/v1/books', { method: 'POST', token, data: { id, name, ...(shared ? { kind: 'shared', memberName } : {}) } }), book => {
        books.value = [...books.value.filter(item => item.id !== book.id), book]
        pendingCreates.delete(key)
      }).then(saved => saved ? id : '')
    }
    const id = `book-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    books.value.push(shared ? newSharedBook(name, id) : { id, name, description: '新的故事，从这一笔开始', icon: 'book', color: '#e1eee7', budget: 500000 })
    persist()
    return id
  }

  function updateBudget(amount: number, expectedVersion?: number): boolean | Promise<boolean> {
    if (!canManageBook(activeBook.value)) { toast('只有账本创建者可以设置共同预算'); return false }
    if (accountId.value) {
      const book = activeBook.value
      return cloudWrite(token => apiRequest<Book>(`/api/v1/books/${book.id}/budget`, { method: 'PUT', token, data: { budget: amount, version: expectedVersion ?? book.version } }), saved => {
        books.value = books.value.map(item => item.id === saved.id ? saved : item)
      })
    }
    if (!canManageBook(activeBook.value)) { toast('只有账本创建者可以设置共同预算'); return false }
    activeBook.value.budget = amount
    persist()
    return true
  }

  function openFamilyExample(mode: FamilyExampleMode = 'owner'): string {
    if (accountId.value) { toast('请在本地体验中打开示例账本'); return '' }
    const example = familyExample(mode)
    if (!books.value.some(book => book.id === example.book.id)) {
      books.value.push(example.book)
      entries.value.push(...example.entries)
    }
    activeBookId.value = example.book.id
    persist()
    return example.book.id
  }

  function createInvitation(bookId: string, replace = false): BookInvitation | undefined | Promise<BookInvitation | undefined> {
    if (accountId.value) {
      const key = `invite:${bookId}:${replace}`
      const id = pendingCreates.get(key) || newId()
      pendingCreates.set(key, id)
      let invitation: BookInvitation | undefined
      return cloudWrite(token => apiRequest<BookInvitation>(`/api/v1/books/${bookId}/invitations`, { method: 'POST', token, data: { id, replace } }), result => {
        invitation = result
        invitations.value = [...invitations.value.filter(item => item.bookId !== bookId), result]
        pendingCreates.delete(key)
      }).then(async saved => { if (saved) await refreshCloud(); return saved ? invitation : undefined })
    }
    const book = books.value.find(item => item.id === bookId)
    if (book?.kind !== 'shared' || !canManageBook(book)) return undefined
    const current = invitations.value.find(invitation => validInvitation(invitation, book))
    if (current && !replace) return current
    invitations.value.filter(invitation => invitation.bookId === bookId).forEach(invitation => { invitation.revoked = true })
    const invitation: BookInvitation = { token: `demo-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`, bookId, expiresAt: Date.now() + 7 * 24 * 60 * 60 * 1000, revoked: false }
    invitations.value.push(invitation)
    persist()
    return invitation
  }

  function revokeInvitation(token: string): boolean | Promise<boolean> {
    const invitation = invitations.value.find(item => item.token === token)
    if (accountId.value && invitation?.id) return cloudWrite(accessToken => apiRequest(`/api/v1/books/${invitation.bookId}/invitations/${invitation.id}`, { method: 'DELETE', token: accessToken }), () => {
      invitation.revoked = true
    }).then(async saved => { if (saved) await refreshCloud(); return saved })
    if (!invitation || !canManageBook(books.value.find(book => book.id === invitation.bookId))) return false
    invitation.revoked = true
    persist()
    return true
  }

  function removeMember(bookId: string, userId: string, expectedVersion?: number): boolean | Promise<boolean> {
    if (accountId.value) {
      const book = books.value.find(item => item.id === bookId)
      return cloudWrite(token => apiRequest<Book>(`/api/v1/books/${bookId}/members/${userId}?version=${expectedVersion ?? book?.version}`, { method: 'DELETE', token }), saved => {
        books.value = books.value.map(item => item.id === bookId ? saved : item)
        invitations.value.filter(item => item.bookId === bookId).forEach(item => { item.revoked = true })
      })
    }
    const book = books.value.find(item => item.id === bookId)
    const member = book?.members?.find(item => item.userId === userId)
    if (book?.kind !== 'shared' || !canManageBook(book) || !member || member.role === 'owner' || member.status !== 'active') return false
    member.status = 'removed'
    // 保留成员身份供历史账单展示，并撤销旧邀请，避免移出后仍可使用旧入口。
    invitations.value.filter(item => item.bookId === bookId).forEach(item => { item.revoked = true })
    persist()
    return true
  }

  async function acceptInvitation(token: string, name: string): Promise<string> {
    let id = ''
    const saved = await cloudWrite(accessToken => apiRequest<Book>('/api/v1/book-invitations/accept', { method: 'POST', token: accessToken, data: { token, name } }), book => {
      books.value = [...books.value.filter(item => item.id !== book.id), book]
      activeBookId.value = book.id
      id = book.id
    })
    if (saved) await refreshCloud()
    return saved ? id : ''
  }

  function purgeBook(id: string): void {
    books.value = books.value.filter(book => book.id !== id)
    entries.value = entries.value.filter(entry => entry.bookId !== id)
    customCategories.value = customCategories.value.filter(category => category.bookId !== id)
    invitations.value = invitations.value.filter(invite => invite.bookId !== id)
    if (activeBookId.value === id) activeBookId.value = books.value[0]?.id || 'daily'
  }

  function leaveBook(id: string, close = false, expectedVersion?: number): Promise<boolean> {
    const book = books.value.find(item => item.id === id)
    return cloudWrite(token => apiRequest(`/api/v1/books/${id}/${close ? 'close' : 'leave'}`, { method: 'POST', token, data: { version: expectedVersion ?? book?.version } }), () => { purgeBook(id) })
  }

  function transferBook(id: string, userId: string, expectedVersion?: number): Promise<boolean> {
    const book = books.value.find(item => item.id === id)
    return cloudWrite(token => apiRequest<Book>(`/api/v1/books/${id}/transfer`, { method: 'POST', token, data: { version: expectedVersion ?? book?.version, userId } }), result => {
      books.value = books.value.map(item => item.id === id ? result : item)
      invitations.value = invitations.value.filter(item => item.bookId !== id)
    })
  }

  function bookActivities(id: string, before?: string): Promise<BookActivity[]> {
    return authorizedRead(`/api/v1/books/${id}/activities${before ? `?before=${before}` : ''}`)
  }

  function resetDemo(): void {
    if (accountId.value) { toast('请在体验模式中恢复演示数据'); return }
    customCategories.value = []
    entries.value = createDemoEntries()
    books.value = initialBooks.map(book => ({ ...book }))
    invitations.value = []
    activeBookId.value = 'daily'
    selectedMonth.value = localDate().slice(0, 7)
    persist()
  }

  // 预算独立管理状态，跟随现有账号、账本和月份；令牌不写入预算缓存。
  watch(() => [accountId.value, activeBookId.value, selectedMonth.value, cloudReady.value, JSON.stringify(books.value)], () => {
    useBudgetStore().connect({ accountId: accountId.value, token: cloudToken, book: activeBook.value, month: selectedMonth.value, ready: cloudReady.value }, () => entries.value)
  }, { immediate: true, flush: 'sync' })
  watch(entries, () => useBudgetStore().ledgerChanged(), { deep: true, flush: 'sync' })

  function categoryOf(id: string) {
    return categories.find(category => category.id === id) || customCategories.value.find(category => category.id === id) || categories[11]
  }

  function categoriesFor(bookId: string, type: EntryType, retainedId?: string) {
    return [...categories.filter(category => category.type === type), ...customCategories.value.filter(category => category.bookId === bookId && category.type === type && (!category.isDeleted || category.id === retainedId))]
  }

  async function saveCategory(bookId: string, type: EntryType, name: string, original?: BookCategory): Promise<boolean> {
    name = name.trim()
    if (!name || [...name].length > 12) { toast('分类名称需为 1 至 12 个字'); return false }
    if (!canWriteBook(books.value.find(book => book.id === bookId))) { toast('你已无权管理这个账本的分类'); return false }
    if (original && (original.bookId !== bookId || original.type !== type || original.isDeleted)) { toast('分类已变化，请刷新后重试'); return false }
    if (categoriesFor(bookId, type).some(category => category.name === name && category.id !== original?.id)) { toast('已有同名分类，请换一个名称'); return false }
    const key = `category:${bookId}:${type}:${name}`
    const id = original?.id || pendingCreates.get(key) || `c_${newId().replace(/-/g, '').slice(0, 20)}`
    const apply = (category: BookCategory) => { customCategories.value = [...customCategories.value.filter(item => item.id !== category.id), category]; pendingCreates.delete(key) }
    if (accountId.value) {
      if (!original) pendingCreates.set(key, id)
      return cloudWrite(token => apiRequest<BookCategory>(`/api/v1/books/${bookId}/categories${original ? `/${id}` : ''}`, { method: original ? 'PUT' : 'POST', token, data: original ? { name, version: original.version } : { id, type, name } }), apply)
    }
    const current = customCategories.value.find(item => item.id === id)
    if (original && (!current || current.isDeleted || current.version !== original.version)) { toast('分类已变化，请刷新后重试'); return false }
    apply({ id, bookId, type, name, icon: original?.icon || 'tag', color: original?.color || '#e1eee7', version: (original?.version || 0) + 1, isDeleted: false })
    persist(); return true
  }

  async function deleteCategory(category: BookCategory): Promise<boolean> {
    if (!canWriteBook(books.value.find(book => book.id === category.bookId))) { toast('你已无权管理这个账本的分类'); return false }
    const current = customCategories.value.find(item => item.id === category.id && item.bookId === category.bookId)
    if (!current) { toast('公共分类固定，不能删除'); return false }
    const apply = (saved: BookCategory) => { customCategories.value = customCategories.value.map(item => item.id === saved.id ? saved : item) }
    if (accountId.value) return cloudWrite(token => apiRequest<BookCategory>(`/api/v1/books/${category.bookId}/categories/${category.id}?version=${category.version}`, { method: 'DELETE', token }), apply)
    if (current.version !== category.version) { toast('分类已变化，请刷新后重试'); return false }
    if (!current.isDeleted) apply({ ...current, isDeleted: true, version: current.version + 1 })
    persist(); return true
  }

  return { customCategories, categoriesFor, saveCategory, deleteCategory, entries, books, invitations, accountId, activeBookId, selectedMonth, storageAvailable, syncing, writing, cloudReady, syncError, legacyEntries, activeBook, bookEntries, monthEntries, expense, income, balance, hydrate, switchAccount, refreshCloud, readEntryReference, readBillExport, recognizeDrafts, recordDrafts, chatRequest, streamChat, streamChatV2, preferenceKey, saveEntry, deleteEntry, selectBook, addBook, updateBudget, openFamilyExample, createInvitation, revokeInvitation, removeMember, acceptInvitation, leaveBook, transferBook, bookActivities, resetDemo, categoryOf }
})
