import { Check, Clock3, X } from 'lucide-react' /* 작업 알림에 쓸 아이콘을 선택한다 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react' /* 작업 알림에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { emptyOperationToasts, operationToastLifetime, updateOperationToasts } from './operationToastState' /* 작업 알림에 필요한 operationToastState 모듈을 불러온다 */
import type { OperationToast } from './operationToastState' /* operationToastState에서 타입 정보만 가져온다 */
import { useOperationToastSound } from './operationToastSoundSettings' /* 작업 알림에 필요한 operationToastSoundSettings 모듈을 불러온다 */
import './operationToasts.css' /* 작업 알림 화면에 operationToasts.css 스타일을 적용한다 */

const ToastContext = createContext<(toast: OperationToast) => void>(() => {}) /* ToastContext 값을 결정할 조건을 비교한다 */
const statusIcons = { pending: Clock3, success: Check, error: X } /* 작업 알림의 statusIcons을 정한다 */
const exitDuration = 120 /* 작업 알림의 exitDuration을 정한다 */

export function useOperationToasts() { /* 작업 알림에서 operation_toasts을 관리한다 */
  return useContext(ToastContext) /* useContext 호출 결과를 반환한다 */
} /* useOperationToasts의 처리 범위를 닫는다 */

export function OperationToastProvider({ children }: { children: ReactNode }) { /* 작업 알림의 OperationToastProvider을 화면에 구성한다 */
  const [state, dispatch] = useReducer(updateOperationToasts, emptyOperationToasts) /* 작업 알림에서 상태를 관리할 훅을 호출한다 */
  const { play } = useOperationToastSound() /* 작업 알림에서 play를 관리할 훅을 호출한다 */
  const announcement = state.announcement /* 작업 알림의 announcement을 정한다 */
  const lastAnnouncement = useRef(0) /* 렌더링 사이에 lastAnnouncement을 보관할 참조를 만든다 */
  useEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    if (!announcement || announcement.sequence <= lastAnnouncement.current) return /* announcement 조건이 성립하지 않는 경우를 처리한다 */
    lastAnnouncement.current = announcement.sequence /* 작업 알림의 lastAnnouncement.current을 정한다 */
    play(announcement.status) /* 작업 알림에서 play를 호출한다 */
  }, [announcement, play]) /* 작업 알림에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const mounted = useRef(false) /* 렌더링 사이에 mounted를 보관할 참조를 만든다 */
  const viewport = useRef<HTMLDivElement>(null) /* 렌더링 사이에 viewport을 보관할 참조를 만든다 */
  useLayoutEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    mounted.current = true /* mounted.current을 참으로 설정한다 */
    const header = document.querySelector('.sitebar') /* querySelector 호출 결과를 헤더 값으로 사용한다 */
    const update = () => { /* 작업 알림에서 사용할 갱신 함수를 정의한다 */
      if (header) viewport.current?.style.setProperty('--operation-header-height', header.getBoundingClientRect().height + 'px') /* 헤더 조건에 따라 작업 알림 처리를 나눈다 */
    } /* update의 처리 범위를 닫는다 */
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(update) /* observer 값을 결정할 조건을 비교한다 */
    if (header) observer?.observe(header) /* 헤더 조건에 따라 작업 알림 처리를 나눈다 */
    update() /* 작업 알림에서 update를 호출한다 */
    return () => { mounted.current = false; observer?.disconnect() } /* 작업 알림 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, []) /* 작업 알림에서 같은 작업을 매번 다시 만들지 않는다 */
  const notify = useCallback((toast: OperationToast) => { /* notify 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    if (mounted.current) dispatch({ toast }) /* mounted.current 조건에 따라 작업 알림 처리를 나눈다 */
  }, []) /* 작업 알림에서 같은 작업을 매번 다시 만들지 않는다 */
  const dismiss = useCallback((id: string, status: OperationToast['status']) => dispatch({ dismiss: id, status }), []) /* dismiss 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */

  return <ToastContext.Provider value={notify}>{/* 작업 알림에서 ToastContext.Provider을 렌더링한다 */}
    {children}{/* children을 화면에 표시한다 */}
    <div className="visually-hidden" role="status" aria-atomic="true">{/* 작업 알림 영역을 배치한다 */}
      {state.announcement && <span key={state.announcement.sequence}>{state.announcement.text}</span>}{/* 표시 조건에 맞는 작업 알림 내용만 렌더링한다 */}
    </div>{/* 작업 알림 영역을 닫는다 */}
    <div ref={viewport} className="operation-toast-stack">{/* 작업 알림 영역을 배치한다 */}
      {state.cards.map((toast) => <ToastCard key={toast.id} toast={toast} onDismiss={dismiss} />)}{/* state.cards을 순서대로 화면에 표시한다 */}
    </div>{/* 작업 알림 영역을 닫는다 */}
  </ToastContext.Provider> /* 작업 알림 ToastContext.Provider을 닫는다 */
} /* OperationToastProvider의 처리 범위를 닫는다 */

function ToastCard({ toast, onDismiss }: { toast: OperationToast; onDismiss: (id: string, status: OperationToast['status']) => void }) { /* 작업 알림의 ToastCard를 화면에 구성한다 */
  const { id, status, title, subtitle, progress, onDetails } = toast /* 작업 알림의 ID를 정한다 */
  const lifetime = operationToastLifetime(toast) /* operationToastLifetime 호출 결과를 lifetime 값으로 사용한다 */
  const Icon = statusIcons[status] /* 지정한 위치에서 아이콘을 읽는다 */
  const [hovered, setHovered] = useState(false) /* hovered를 화면 상태로 두고 갱신 함수를 받는다 */
  const [focused, setFocused] = useState(false) /* focused를 화면 상태로 두고 갱신 함수를 받는다 */
  const [hidden, setHidden] = useState(() => document.hidden) /* hidden을 화면 상태로 두고 갱신 함수를 받는다 */
  const [leaving, setLeaving] = useState(false) /* leaving을 화면 상태로 두고 갱신 함수를 받는다 */
  const clock = useRef({ remaining: lifetime }) /* 렌더링 사이에 clock을 보관할 참조를 만든다 */
  const previousFocus = useRef<HTMLElement | null>(null) /* 렌더링 사이에 previousFocus을 보관할 참조를 만든다 */

  useLayoutEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    clock.current = { remaining: lifetime } /* 작업 알림의 clock.current을 정한다 */
    setLeaving(false) /* Leaving을 새 상태로 갱신한다 */
  }, [status, lifetime]) /* 작업 알림에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    const update = () => setHidden(document.hidden) /* 작업 알림에서 사용할 갱신 함수를 정의한다 */
    document.addEventListener('visibilitychange', update) /* 작업 알림에서 처리할 브라우저 이벤트를 등록한다 */
    return () => document.removeEventListener('visibilitychange', update) /* 더 이상 필요 없는 작업 알림 이벤트 연결을 해제한다 */
  }, []) /* 작업 알림에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    const current = clock.current /* 작업 알림의 현재를 정한다 */
    if (current.remaining === undefined || hovered || focused || hidden || leaving) return /* current.remaining 값이 있는지 확인한다 */
    const start = performance.now() /* now 호출 결과를 시작 값으로 사용한다 */
    const timer = window.setTimeout(() => setLeaving(true), current.remaining) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => { /* 작업 알림 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      window.clearTimeout(timer) /* 기존 작업 알림 예약을 취소해 중복 실행을 막는다 */
      if (current.remaining !== undefined) current.remaining = Math.max(0, current.remaining - (performance.now() - start)) /* current.remaining 값이 있는지 확인한다 */
    } /* ToastCard의 처리 범위를 닫는다 */
  }, [status, lifetime, hovered, focused, hidden, leaving]) /* 작업 알림에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 작업 알림 상태와 외부 동작을 동기화한다 */
    if (!leaving) return /* leaving 조건이 성립하지 않는 경우를 처리한다 */
    const timer = window.setTimeout(() => onDismiss(id, status), exitDuration) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(timer) /* 기존 작업 알림 예약을 취소해 중복 실행을 막는다 */
  }, [id, status, leaving, onDismiss]) /* 작업 알림에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function close(restoreFocus: boolean) { /* restoreFocus을 받아 작업 알림의 close 작업을 처리한다 */
    if (restoreFocus && focused) { /* restoreFocus 조건에 따라 작업 알림 처리를 나눈다 */
      const origin = previousFocus.current /* 작업 알림의 출처를 정한다 */
      if (origin?.isConnected && origin.getClientRects().length) origin.focus({ preventScroll: true }) /* 출처 조건에 따라 작업 알림 처리를 나눈다 */
      else document.getElementById('main-content')?.focus({ preventScroll: true }) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
    } /* close의 처리 범위를 닫는다 */
    setLeaving(true) /* Leaving을 새 상태로 갱신한다 */
  } /* close의 처리 범위를 닫는다 */

  return <div className="operation-toast" data-status={status} data-leaving={leaving || undefined} /* 작업 알림 영역을 배치한다 */
    onPointerEnter={() => setHovered(true)} onPointerLeave={() => setHovered(false)} /* onPointerEnter을 하위 컴포넌트에 전달한다 */
    onFocus={(event) => { /* onFocus을 하위 컴포넌트에 전달한다 */
      if (!event.currentTarget.contains(event.relatedTarget)) { /* event.currentTarget.contains 조건이 성립하지 않는 경우를 처리한다 */
        previousFocus.current = event.relatedTarget instanceof HTMLElement ? event.relatedTarget : null /* 조건에 맞춰 previousFocus.current을 선택한다 */
        setFocused(true) /* Focused를 새 상태로 갱신한다 */
      } /* ToastCard의 처리 범위를 닫는다 */
    }} /* ToastCard의 처리 범위를 닫는다 */
    onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false) }} /* onBlur을 하위 컴포넌트에 전달한다 */
    onKeyDown={(event) => { /* 작업 알림에서 키보드 입력을 처리한다 */
      if (event.key === 'Escape') { event.stopPropagation(); close(true) } /* event.key 값이 비교 기준과 일치하는지 확인한다 */
    }}>{/* ToastCard의 처리 범위를 닫는다 */}
    <span className="operation-toast-mark" aria-hidden="true"><Icon size={16} strokeWidth={2} /></span>{/* 작업 알림의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <div className="operation-toast-copy">{/* 작업 알림 영역을 배치한다 */}
      <strong>{title}</strong>{/* 제목을 강조 문구에 표시한다 */}
      {subtitle && <span>{subtitle}</span>}{/* 표시 조건에 맞는 작업 알림 내용만 렌더링한다 */}
      {status === 'pending' && progress && progress.total > 0 && <progress aria-label={title + ' 진행률'} /* 표시 조건에 맞는 작업 알림 내용만 렌더링한다 */
        value={Math.max(0, Math.min(progress.completed, progress.total))} max={progress.total} />}{/* 작업 알림에서 화면의 입력값을 현재 상태와 맞춘다 */}
      {status === 'error' && onDetails && <button type="button" className="operation-toast-details" /* 표시 조건에 맞는 작업 알림 내용만 렌더링한다 */
        onClick={() => { onDetails(); close(false) }}>실행 상세 보기</button>}{/* 작업 알림에서 클릭할 때 처리할 작업을 연결한다 */}
    </div>{/* 작업 알림 영역을 닫는다 */}
    <button type="button" className="operation-toast-close" aria-label={title + ' 알림 닫기'} /* 작업 알림 작업 버튼을 화면에 배치한다 */
      onClick={() => close(true)}><X size={16} aria-hidden="true" /></button>{/* 작업 알림에서 클릭할 때 처리할 작업을 연결한다 */}
  </div> /* 작업 알림 영역을 닫는다 */
} /* ToastCard의 처리 범위를 닫는다 */
