import { Check, Clock3, X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { emptyOperationToasts, operationToastLifetime, updateOperationToasts } from './operationToastState'
import type { OperationToast } from './operationToastState'
import { useOperationToastSound } from './operationToastSoundSettings'
import './operationToasts.css'

const ToastContext = createContext<(toast: OperationToast) => void>(() => {})
const statusIcons = { pending: Clock3, success: Check, error: X }
const exitDuration = 120

export function useOperationToasts() {
  return useContext(ToastContext)
}

export function OperationToastProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(updateOperationToasts, emptyOperationToasts)
  const { play } = useOperationToastSound()
  const announcement = state.announcement
  const lastAnnouncement = useRef(0)
  useEffect(() => {
    if (!announcement || announcement.sequence <= lastAnnouncement.current) return
    lastAnnouncement.current = announcement.sequence
    play(announcement.status)
  }, [announcement, play])

  const mounted = useRef(false)
  const viewport = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    mounted.current = true
    const header = document.querySelector('.sitebar')
    const update = () => {
      if (header) viewport.current?.style.setProperty('--operation-header-height', header.getBoundingClientRect().height + 'px')
    }
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(update)
    if (header) observer?.observe(header)
    update()
    return () => { mounted.current = false; observer?.disconnect() }
  }, [])
  const notify = useCallback((toast: OperationToast) => {
    if (mounted.current) dispatch({ toast })
  }, [])
  const dismiss = useCallback((id: string, status: OperationToast['status']) => dispatch({ dismiss: id, status }), [])

  return <ToastContext.Provider value={notify}>
    {children}
    <div className="visually-hidden" role="status" aria-atomic="true">
      {state.announcement && <span key={state.announcement.sequence}>{state.announcement.text}</span>}
    </div>
    <div ref={viewport} className="operation-toast-stack">
      {state.cards.map((toast) => <ToastCard key={toast.id} toast={toast} onDismiss={dismiss} />)}
    </div>
  </ToastContext.Provider>
}

function ToastCard({ toast, onDismiss }: { toast: OperationToast; onDismiss: (id: string, status: OperationToast['status']) => void }) {
  const { id, status, title, subtitle, progress, onDetails } = toast
  const lifetime = operationToastLifetime(toast)
  const Icon = statusIcons[status]
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const [hidden, setHidden] = useState(() => document.hidden)
  const [leaving, setLeaving] = useState(false)
  const clock = useRef({ remaining: lifetime })
  const previousFocus = useRef<HTMLElement | null>(null)

  useLayoutEffect(() => {
    clock.current = { remaining: lifetime }
    setLeaving(false)
  }, [status, lifetime])

  useEffect(() => {
    const update = () => setHidden(document.hidden)
    document.addEventListener('visibilitychange', update)
    return () => document.removeEventListener('visibilitychange', update)
  }, [])

  useEffect(() => {
    const current = clock.current
    if (current.remaining === undefined || hovered || focused || hidden || leaving) return
    const start = performance.now()
    const timer = window.setTimeout(() => setLeaving(true), current.remaining)
    return () => {
      window.clearTimeout(timer)
      if (current.remaining !== undefined) current.remaining = Math.max(0, current.remaining - (performance.now() - start))
    }
  }, [status, lifetime, hovered, focused, hidden, leaving])

  useEffect(() => {
    if (!leaving) return
    const timer = window.setTimeout(() => onDismiss(id, status), exitDuration)
    return () => window.clearTimeout(timer)
  }, [id, status, leaving, onDismiss])

  function close(restoreFocus: boolean) {
    if (restoreFocus && focused) {
      const origin = previousFocus.current
      if (origin?.isConnected && origin.getClientRects().length) origin.focus({ preventScroll: true })
      else document.getElementById('main-content')?.focus({ preventScroll: true })
    }
    setLeaving(true)
  }

  return <div className="operation-toast" data-status={status} data-leaving={leaving || undefined}
    onPointerEnter={() => setHovered(true)} onPointerLeave={() => setHovered(false)}
    onFocus={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) {
        previousFocus.current = event.relatedTarget instanceof HTMLElement ? event.relatedTarget : null
        setFocused(true)
      }
    }}
    onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false) }}
    onKeyDown={(event) => {
      if (event.key === 'Escape') { event.stopPropagation(); close(true) }
    }}>
    <span className="operation-toast-mark" aria-hidden="true"><Icon size={16} strokeWidth={2} /></span>
    <div className="operation-toast-copy">
      <strong>{title}</strong>
      {subtitle && <span>{subtitle}</span>}
      {status === 'pending' && progress && progress.total > 0 && <progress aria-label={title + ' 진행률'}
        value={Math.max(0, Math.min(progress.completed, progress.total))} max={progress.total} />}
      {status === 'error' && onDetails && <button type="button" className="operation-toast-details"
        onClick={() => { onDetails(); close(false) }}>실행 상세 보기</button>}
    </div>
    <button type="button" className="operation-toast-close" aria-label={title + ' 알림 닫기'}
      onClick={() => close(true)}><X size={16} aria-hidden="true" /></button>
  </div>
}
