import { normalizeAccountHandle } from './auth'
import { useAuthStore } from '@/store/auth'

export interface InvitationTarget {
  userId: string
  accountHandle: string
  nickname: string | null
}

export const invitationStatus = {
  pending: '待处理', accepted: '已同意', declined: '已拒绝', revoked: '已撤销', expired: '已过期',
}

export type InvitationDecision = 'accepted' | 'declined'

export interface DirectBookInvitation {
  id: string
  bookId: string
  bookName: string
  inviterName: string
  recipientName: string
  recipientHandle: string
  status: keyof typeof invitationStatus
  expiresAt: number
}

interface InvitationPage {
  items: DirectBookInvitation[]
  nextCursor: string | null
}

function directPath(bookId: string): string {
  return `/api/v1/books/${encodeURIComponent(bookId)}/direct-invitations`
}

function pageQuery(before?: string): string {
  return before ? `?before=${encodeURIComponent(before)}` : ''
}

export function useDirectBookInvitations() {
  const auth = useAuthStore()
  return {
    lookup: (bookId: string, value: string) => auth.requestForAccount<InvitationTarget>(`${directPath(bookId)}/lookup`, {
      method: 'POST', data: { account_handle: normalizeAccountHandle(value) },
    }),
    send: (bookId: string, target: InvitationTarget, id: string) => auth.requestForAccount<DirectBookInvitation>(directPath(bookId), {
      method: 'POST', data: { id, recipientId: target.userId, accountHandle: target.accountHandle },
    }),
    sent: (bookId: string, before?: string) => auth.requestForAccount<InvitationPage>(directPath(bookId) + pageQuery(before)),
    revoke: (bookId: string, id: string) => auth.requestForAccount<DirectBookInvitation>(`${directPath(bookId)}/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    inbox: (before?: string) => auth.requestForAccount<InvitationPage>(`/api/v1/book-invitations/inbox${pageQuery(before)}`),
    respond: (id: string, decision: InvitationDecision) => auth.requestForAccount<DirectBookInvitation>(`/api/v1/book-invitations/${encodeURIComponent(id)}/decision`, {
      method: 'POST', data: { decision },
    }),
  }
}
