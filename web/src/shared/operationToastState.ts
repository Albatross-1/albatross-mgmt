export type OperationToast = { /* 알림 상태에서 사용할 OperationToast 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  subtitle?: string /* subtitle 항목에 대응하는 값을 지정한다 */
  status: 'pending' | 'success' | 'error' /* 상태 항목에 대응하는 값을 지정한다 */
  progress?: { completed: number; total: number } /* 진행률 항목에 대응하는 값을 지정한다 */
  onDetails?: () => void /* onDetails 호출에 필요한 인수를 정한다 */
} /* OperationToast의 처리 범위를 닫는다 */

type State = { /* 알림 상태에서 사용할 State 타입을 정의한다 */
  cards: OperationToast[] /* cards 항목에 대응하는 값을 지정한다 */
  seen: ReadonlyMap<string, OperationToast['status']> /* seen 항목에 대응하는 값을 지정한다 */
  announcement?: { text: string; sequence: number; status: OperationToast['status'] } /* announcement 항목에 대응하는 값을 지정한다 */
} /* State의 처리 범위를 닫는다 */

export const emptyOperationToasts: State = { cards: [], seen: new Map() } /* emptyOperationToasts 항목을 키별로 관리한다 */

type Action = { toast: OperationToast } | { dismiss: string; status: OperationToast['status'] } /* 알림 상태에서 사용할 Action 타입을 정의한다 */

export function updateOperationToasts(state: State, action: Action): State { /* 알림 상태에서 operation_toasts을 갱신한다 */
  if ('dismiss' in action) { /* 알림 상태 조건에 따라 알림 상태 처리를 나눈다 */
    const cards = state.cards.filter((card) => card.id !== action.dismiss || card.status !== action.status) /* cards 조건에 맞는 항목만 남긴다 */
    return cards.length === state.cards.length ? state : { ...state, cards } /* 알림 상태의 조건 충족 여부를 반환한다 */
  } /* updateOperationToasts의 처리 범위를 닫는다 */
  const { toast } = action /* 알림 상태의 toast을 정한다 */
  const seenStatus = state.seen.get(toast.id) /* get 호출 결과를 seenStatus 값으로 사용한다 */
  if (seenStatus && seenStatus !== 'pending') return state /* seenStatus 조건에 해당하면 여기서 결과를 반환한다 */

  const existing = state.cards.find((card) => card.id === toast.id) /* existing 조건을 만족하는 항목을 찾는다 */
  if (seenStatus === toast.status && !existing) return state /* seenStatus 조건에 해당하면 여기서 결과를 반환한다 */
  const sameStatus = existing?.status === toast.status /* sameStatus 값을 결정할 조건을 비교한다 */
  if (sameStatus && existing.title === toast.title && existing.subtitle === toast.subtitle /* sameStatus 값이 비교 기준과 일치하는지 확인한다 */
    && existing.progress?.completed === toast.progress?.completed && existing.progress?.total === toast.progress?.total) return state /* existing.progress 조건도 함께 만족해야 한다 */

  const cards = existing ? state.cards.map((card) => card.id === toast.id ? toast : card) : [...state.cards, toast] /* 각 항목을 변환해 cards을 만든다 */
  if (seenStatus === toast.status) return { ...state, cards } /* seenStatus 조건에 해당하면 여기서 결과를 반환한다 */
  const seen = new Map(state.seen) /* seen 항목을 키별로 관리한다 */
  seen.set(toast.id, toast.status) /* seen을 저장한다 */
  return { cards, seen, announcement: { text: [toast.title, toast.subtitle].filter(Boolean).join('. '), /* 알림 상태 처리 결과를 호출부에 반환한다 */
    status: toast.status, sequence: (state.announcement?.sequence ?? 0) + 1 } } /* 상태 항목에 대응하는 값을 지정한다 */
} /* updateOperationToasts의 처리 범위를 닫는다 */

export function operationToastLifetime(toast: OperationToast) { /* toast을 받아 알림 상태의 operationToastLifetime 작업을 처리한다 */
  if (toast.status === 'pending' && toast.progress) return undefined /* toast.status 값이 있는지 확인한다 */
  return toast.status === 'error' ? 4_000 : 3_500 /* 알림 상태의 조건 충족 여부를 반환한다 */
} /* operationToastLifetime의 처리 범위를 닫는다 */
