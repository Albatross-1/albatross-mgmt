// A refresh during a read schedules one follow-up. Only one read can be in flight.
export function startPolling(read: (signal: AbortSignal) => Promise<number | undefined>) {
  const controller = new AbortController()
  let timer: number | undefined
  let running = false
  let refreshPending = false
  async function refresh() {
    if (controller.signal.aborted) return
    if (running) {
      refreshPending = true
      return
    }
    window.clearTimeout(timer)
    running = true
    let delay: number | undefined
    try {
      delay = await read(controller.signal)
    } finally {
      running = false
      if (!controller.signal.aborted) {
        if (refreshPending) {
          refreshPending = false
          void refresh()
        } else if (delay !== undefined) {
          timer = window.setTimeout(refresh, delay)
        }
      }
    }
  }
  void refresh()
  return {
    refresh: () => { void refresh() },
    stop: () => { controller.abort(); window.clearTimeout(timer) },
  }
}

export const operationPollInterval = 800
