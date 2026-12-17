import { managementFetch } from '../../api/client.ts'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'

export type ManagedStack = {
  stack_id: string
  display_name: string
  os: string | null
  project: string
  region: string
  vpc_id: string | null
  vpc_mode?: 'new' | 'existing' | 'terraform' | null
  terraform_available?: boolean | null
  configuration_id?: string | null
  alb_probes_configured?: boolean | null
}

const selectionEvent = 'albatross:stack'

function subscribe(listener: () => void) {
  window.addEventListener(selectionEvent, listener)
  window.addEventListener('popstate', listener)
  return () => {
    window.removeEventListener(selectionEvent, listener)
    window.removeEventListener('popstate', listener)
  }
}

function selectedStack() {
  return new URLSearchParams(window.location.search).get('stack_id') ?? undefined
}

function selectStack(stackId?: string) {
  const url = new URL(window.location.href)
  if (stackId) url.searchParams.set('stack_id', stackId)
  else url.searchParams.delete('stack_id')
  if (url.href !== window.location.href) {
    const current = url.hash.split('/')
    if (current[0] === '#incidents' || current[0] === '#reports') {
      url.hash = current[0] === '#reports' && current[1] === 'incident' ? '#reports/incident' : current[0]
    }
    window.history.replaceState(null, '', url)
    window.dispatchEvent(new Event(selectionEvent))
  }
}

export function scopedApi(path: string, stackId = selectedStack()) {
  if (!stackId || __MGMT_ENV__ !== 'prod') return path
  const url = new URL(path, window.location.origin)
  url.searchParams.set('stack_id', stackId)
  return url.pathname + url.search
}

function isStackList(stacks: unknown): stacks is ManagedStack[] {
  return Array.isArray(stacks) && stacks.every((stack) => stack && typeof stack.stack_id === 'string' &&
    typeof stack.display_name === 'string' && typeof stack.project === 'string' && typeof stack.region === 'string')
}

export function useStackDirectory() {
  const selected = useSyncExternalStore(subscribe, selectedStack)
  const [directory, setDirectory] = useState<{
    stacks: ManagedStack[]; hiddenStacks: ManagedStack[]; canHide: boolean
    loading: boolean; registryAvailable: boolean; error?: string
  }>({ stacks: [], hiddenStacks: [], canHide: false, loading: true, registryAvailable: false })
  const requestedStack = useRef<string | undefined>(undefined)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await managementFetch('/api/stacks', { signal: controller.signal })
        // The earlier, single-project API works without a stack query parameter.
        if (response.status === 404 || response.status === 405) {
          if (!controller.signal.aborted) {
            selectStack()
            setDirectory({ stacks: [], hiddenStacks: [], canHide: false, loading: false, registryAvailable: false })
          }
          return
        }
        if (!response.ok) throw new Error('AWS 환경 목록을 불러오지 못했습니다.')
        const payload: { stacks?: unknown; hidden_stacks?: unknown; default_stack_id?: string | null } | null = await response.json()
        const registered = payload?.stacks
        const hidden = payload?.hidden_stacks ?? []
        if (!isStackList(registered) || !isStackList(hidden)) {
          throw new Error('AWS 환경 목록 응답을 확인하세요.')
        }
        if (!controller.signal.aborted) {
          const current = requestedStack.current ?? selectedStack()
          const initial = registered.find((stack) => stack.stack_id === current)
            ?? registered.find((stack) => stack.stack_id === payload?.default_stack_id) ?? registered[0]
          requestedStack.current = undefined
          selectStack(initial?.stack_id)
          setDirectory({ stacks: registered, hiddenStacks: hidden, loading: false, registryAvailable: true,
            canHide: response.headers.get('X-Albatross-Stack-Visibility') === '1' })
        }
      } catch (error) {
        if (!controller.signal.aborted) setDirectory((previous) => ({ ...previous, loading: false,
          error: error instanceof Error ? error.message : 'AWS 환경 목록을 불러오지 못했습니다.' }))
      }
    }
    void load()
    return () => controller.abort()
  }, [attempt])

  const active = directory.stacks.find((stack) => stack.stack_id === selected)
  return { ...directory, active, select: selectStack, refresh: (stackId?: string) => {
    if (stackId) requestedStack.current = stackId
    setDirectory((previous) => ({ ...previous, loading: true, error: undefined }))
    retry((previous) => previous + 1)
  } }
}
