export type OperationToast = {
  id: string
  title: string
  subtitle?: string
  status: 'pending' | 'success' | 'error'
  progress?: { completed: number; total: number }
  onDetails?: () => void
}

type State = {
  cards: OperationToast[]
  seen: ReadonlyMap<string, OperationToast['status']>
  announcement?: { text: string; sequence: number; status: OperationToast['status'] }
}

export const emptyOperationToasts: State = { cards: [], seen: new Map() }

type Action = { toast: OperationToast } | { dismiss: string; status: OperationToast['status'] }

export function updateOperationToasts(state: State, action: Action): State {
  if ('dismiss' in action) {
    const cards = state.cards.filter((card) => card.id !== action.dismiss || card.status !== action.status)
    return cards.length === state.cards.length ? state : { ...state, cards }
  }
  const { toast } = action
  const seenStatus = state.seen.get(toast.id)
  if (seenStatus && seenStatus !== 'pending') return state

  const existing = state.cards.find((card) => card.id === toast.id)
  if (seenStatus === toast.status && !existing) return state
  const sameStatus = existing?.status === toast.status
  if (sameStatus && existing.title === toast.title && existing.subtitle === toast.subtitle
    && existing.progress?.completed === toast.progress?.completed && existing.progress?.total === toast.progress?.total) return state

  const cards = existing ? state.cards.map((card) => card.id === toast.id ? toast : card) : [...state.cards, toast]
  if (seenStatus === toast.status) return { ...state, cards }
  const seen = new Map(state.seen)
  seen.set(toast.id, toast.status)
  return { cards, seen, announcement: { text: [toast.title, toast.subtitle].filter(Boolean).join('. '),
    status: toast.status, sequence: (state.announcement?.sequence ?? 0) + 1 } }
}

export function operationToastLifetime(toast: OperationToast) {
  if (toast.status === 'pending' && toast.progress) return undefined
  return toast.status === 'error' ? 4_000 : 3_500
}
