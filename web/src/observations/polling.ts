// Let a tab returning directly to another menu unmount its old reads first.
export function watchVisibility(notify: (visible: boolean) => void) {
  if (typeof document === 'undefined') return () => {}
  let timer: number | undefined
  function changed() {
    window.clearTimeout(timer)
    if (document.hidden) notify(false)
    else timer = window.setTimeout(() => notify(!document.hidden), 150)
  }
  document.addEventListener('visibilitychange', changed)
  return () => {
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', changed)
  }
}

// A burst of refreshes schedules one follow-up. Hide/stop cancels reads only.
// A read that ignores cancellation cannot update a subsequent polling session.
export function startPolling(read: (signal: AbortSignal) => Promise<number | undefined>) {
  const page = typeof document === 'undefined' ? undefined : document
  let controller: AbortController | undefined
  let timer: number | undefined
  let refreshPending = false
  let stopped = false

  async function refresh() {
    if (stopped || page?.hidden) return
    if (controller) {
      refreshPending = true
      return
    }
    window.clearTimeout(timer)
    const current = new AbortController()
    controller = current
    let delay: number | undefined
    try {
      delay = await read(current.signal)
    } finally {
      if (controller === current) {
        controller = undefined
        if (refreshPending) {
          refreshPending = false
          void refresh()
        } else if (delay !== undefined) {
          timer = window.setTimeout(refresh, delay)
        }
      }
    }
  }

  function pause() {
    window.clearTimeout(timer)
    refreshPending = false
    controller?.abort()
    controller = undefined
  }
  const unsubscribe = watchVisibility((visible) => {
    if (visible) void refresh()
    else pause()
  })
  void refresh()
  return {
    refresh: () => { void refresh() },
    stop: () => {
      stopped = true
      unsubscribe()
      pause()
    },
  }
}

export const operationPollInterval = 800
export const idleRefreshMs = 30_000
