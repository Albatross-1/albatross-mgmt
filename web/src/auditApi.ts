import { scopedApi } from './stackScope'
import { useCallback, useEffect, useRef, useState } from 'react'

export type AuditTarget = { id: string; name: string; allow_auditd_repair: boolean }
export type CceScope = 'linux' | 'nginx' | 'postgresql'
export type ScanScope = 'auto' | CceScope
export type AuditScope = ScanScope | 'fastapi'
export type CceCheck = { code: string; scope: CceScope; title: string; script?: string | null }
export type CceRepository = {
  id: 'unix' | 'web' | 'dbms'
  name: string
  branches: string[]
  branch_status: 'disabled' | 'ready' | 'unavailable'
  source: { branch: string; revision: string } | null
}
export type Catalog = {
  revision: string
  repositories?: CceRepository[]
  ready: boolean
  web16_ready?: boolean
  targets: AuditTarget[]
  scopes?: { id: ScanScope; label: string; service: string | null }[]
  checks?: CceCheck[]
}
export type Verdict = 'pass' | 'fail' | 'unknown'
export type Assessment = 'automatic' | 'manual' | 'not_applicable' | 'error'
export type FixDescription = {
  mode: 'auto' | 'manual'
  description: string
  impact: string
  requires_consent: boolean
  command_template: string[]
  rollback_command: string[]
  platform_commands?: { platform: string; command_template: string[]; rollback_command: string[] }[]
  inputs: { name: string; format: string; description: string; example: unknown; required: boolean }[]
}
export type FixResult = {
  outcome: string
  plan: string[]
  changed: boolean
  message: string
  before: { status: Verdict; evidence: string } | null
  after: { status: Verdict; evidence: string } | null
}
export type FixJob = {
  id: string
  source_id: string
  operation: 'preview' | 'apply' | 'rollback'
  state: 'queued' | 'running' | 'ready' | 'failed' | 'succeeded'
  preview: FixResult | null
  result: FixResult | null
  backup_id: string | null
  error: string | null
}
export type FindingGuide = {
  edition?: number | null
  page?: number | null
  severity?: '상' | '중' | '하' | null
  category: string
  check: string
  remediation: string
  method: 'automatic' | 'manual'
  script?: boolean
  remediable?: boolean
  fix_revision?: string | null
  fix?: FixDescription | null
}
export type Finding = {
  code: string
  scope: string
  title: string
  status: Verdict
  assessment?: Assessment | null
  evidence: string
  cce?: string | null
  remedy?: 'enable_auditd' | null
  guide?: FindingGuide | null
  checked_at?: string | null
  fix_candidates?: string[]
}
export type AuditRun = {
  id: string
  node_id: string
  node_name: string
  revision: string
  audit_scope?: AuditScope
  kind: 'scan' | 'repair'
  state: 'queued' | 'running' | 'succeeded' | 'failed'
  requested_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
  web16_plan_id?: string | null
  progress?: { stage: 'discovering' | 'staging' | 'checking' | 'collecting'; scopes: CceScope[]; codes: string[]; platform?: string | null } | null
}
export type AuditDetail = AuditRun & {
  report: { platform: { label: string }; address?: string | null; services: { name: string; unit: string }[]; findings: Finding[] } | null
}

export type Web16Change = {
  file: string
  directive: string
  edits: number
  before: { status: Verdict; evidence: string }
  message: string
}

export type Web16Plan = {
  id: string
  state: 'queued' | 'running' | 'ready' | 'failed' | 'used'
  change: Web16Change | null
  error: string | null
}

export const pendingRun = (run: AuditRun) => run.state === 'queued' || run.state === 'running'

export const auditScopeLabels = { auto: '서버별 자동 선택', linux: 'Unix', nginx: 'Web · Nginx', postgresql: 'DB · PostgreSQL' } satisfies Record<ScanScope, string>

export function catalogHasChecks(catalog: Catalog | undefined, scope: AuditScope = 'auto') {
  if (!catalog?.ready || scope === 'fastapi') return false
  return catalog.checks?.some((check) => scope === 'auto' || check.scope === scope)
    ?? (scope === 'auto' || Boolean(catalog.scopes?.some(({ id }) => id === scope)))
}

export function selectedCceScopes(scope: ScanScope, services: string[]): CceScope[] {
  if (scope !== 'auto') return [scope]
  const scopes: CceScope[] = ['linux']
  if (services.includes('Nginx')) scopes.push('nginx')
  if (services.includes('PostgreSQL')) scopes.push('postgresql')
  return scopes
}

export function auditScopeLabel(catalog?: Catalog, scope: AuditScope = 'auto') {
  return catalog?.scopes?.find(({ id }) => id === scope)?.label ?? (scope === 'fastapi' ? 'FastAPI' : auditScopeLabels[scope])
}

async function auditRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(scopedApi(`/api/audit${path}`), { cache: 'no-store', ...options })
  const body = await response.json().catch(() => undefined)
  if (!response.ok || body === undefined) {
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : detail?.message
    throw new Error(message ?? '점검 API에 연결하지 못했습니다.')
  }
  return body
}

function post<T>(path: string, body: object = {}, signal?: AbortSignal) {
  return auditRequest<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })
}

export const getCatalog = (signal: AbortSignal) => auditRequest<Catalog>('/catalog', { signal })
export const syncCatalog = (source?: { repository: CceRepository['id']; branch: string }, signal?: AbortSignal) =>
  post<Catalog>('/catalog/sync', source ?? {}, signal)
export const startScans = (nodeIds: string[], scope: ScanScope = 'auto') => post<AuditRun[]>('/runs', {
  node_ids: nodeIds, ...(scope === 'auto' ? {} : { audit_scope: scope }),
})
export const getAuditReport = (id: string, signal: AbortSignal) => auditRequest<AuditDetail>(`/runs/${encodeURIComponent(id)}`, { signal })
export const requestRepair = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/repair`)
export const requestRecheck = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/recheck`)
const web16Path = (id: string) => `/runs/${encodeURIComponent(id)}/web16-plan`
export const getWeb16Plan = (id: string, signal: AbortSignal) => auditRequest<Web16Plan | null>(web16Path(id), { signal })
export const requestWeb16Plan = (id: string) => post<Web16Plan>(web16Path(id))
export const applyWeb16Plan = (id: string, planId: string) => post<AuditRun>(`${web16Path(id)}/${encodeURIComponent(planId)}/apply`)

const fixPath = (node: string, code: string) => `/fixes/${encodeURIComponent(node)}/${encodeURIComponent(code)}`
export const getFixJob = (node: string, code: string, signal: AbortSignal) =>
  auditRequest<FixJob | null>(fixPath(node, code), { signal })
export const requestFixJob = (node: string, code: string, operation: FixJob['operation'], body: object) =>
  post<FixJob>(`${fixPath(node, code)}/${operation}`, body)

export function useAuditCatalog(active: boolean, syncOnEntry = false) {
  const [state, setState] = useState<{ catalog?: Catalog; error?: string }>({})
  const [request, setRequest] = useState(0)
  const [syncing, setSyncing] = useState(false)
  const [syncError, setSyncError] = useState<string>()
  const attemptedSync = useRef(false)

  useEffect(() => {
    if (!active) {
      attemptedSync.current = false
      setState({})
      setSyncing(false)
      setSyncError(undefined)
      return
    }

    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        let catalog = await getCatalog(controller.signal)
        if (controller.signal.aborted) return
        if (syncOnEntry && !attemptedSync.current && catalog.repositories?.length) {
          setState({ catalog })
          setSyncing(true)
          try {
            catalog = await syncCatalog(undefined, controller.signal)
          } catch (error) {
            if (!controller.signal.aborted) {
              setSyncError(error instanceof Error ? error.message : 'CCE main 브랜치를 동기화하지 못했습니다.')
            }
          } finally {
            if (!controller.signal.aborted) {
              attemptedSync.current = true
              setSyncing(false)
            }
          }
        }
        if (!controller.signal.aborted) setState({ catalog })
      } catch (error) {
        if (!controller.signal.aborted) {
          setState({ error: error instanceof Error ? error.message : '점검 설정을 조회하지 못했습니다.' })
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, request, syncOnEntry])

  return {
    ...state,
    syncing,
    syncError,
    reload: (catalog?: Catalog) => {
      if (catalog) {
        setState({ catalog })
        setSyncError(undefined)
      }
      setRequest((previous) => previous + 1)
    },
  }
}

export function useAuditRuns() {
  const [state, setState] = useState<{ runs?: AuditRun[]; error?: string }>({})
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      let delay = 5_000
      try {
        const runs = await auditRequest<AuditRun[]>('/runs', { signal: controller.signal })
        if (controller.signal.aborted) return
        setState({ runs })
        if (runs.some(pendingRun)) delay = 2_000
      } catch (error) {
        if (!controller.signal.aborted) setState({ error: error instanceof Error ? error.message : '점검 상태를 조회하지 못했습니다.' })
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, delay)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [refresh])
  const reload = useCallback(() => setRefresh((value) => value + 1), [])
  return { ...state, reload }
}
