import { usePageVisible } from '../../observations/visibility' /* 점검 API에 필요한 visibility 모듈을 불러온다 */
import { idleRefreshMs } from '../../observations/polling' /* 점검 API에 필요한 polling 모듈을 불러온다 */
import { jsonPost, requestJson } from '../../api/client.ts' /* 점검 API에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../stacks/stackScope' /* 점검 API에 필요한 stackScope 모듈을 불러온다 */
import { useEffect, useRef, useState } from 'react' /* 점검 API에 필요한 React 기능을 불러온다 */

export type AuditTarget = { id: string; name: string; allow_auditd_repair: boolean; instance_id?: string | null } /* 점검 API에서 사용할 AuditTarget 타입을 정의한다 */
export type CceScope = 'linux' | 'nginx' | 'postgresql' /* 점검 API에서 사용할 CceScope 타입을 정의한다 */
export type ScanScope = 'auto' | CceScope /* 점검 API에서 사용할 ScanScope 타입을 정의한다 */
export type AuditScope = ScanScope | 'fastapi' /* 점검 API에서 사용할 AuditScope 타입을 정의한다 */
export type CceCheck = { code: string; scope: CceScope; title: string; script?: string | null } /* 점검 API에서 사용할 CceCheck 타입을 정의한다 */
export type CceRepository = { /* 점검 API에서 사용할 CceRepository 타입을 정의한다 */
  id: 'unix' | 'web' | 'dbms' /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  branches: string[] /* 브랜치 목록 항목에 대응하는 값을 지정한다 */
  branch_status: 'disabled' | 'ready' | 'unavailable' /* 브랜치 상태 항목에 대응하는 값을 지정한다 */
  source: { branch: string; revision: string } | null /* 원본 항목에 대응하는 값을 지정한다 */
} /* CceRepository의 처리 범위를 닫는다 */
export type Catalog = { /* 점검 API에서 사용할 Catalog 타입을 정의한다 */
  revision: string /* 리비전 항목에 대응하는 값을 지정한다 */
  repositories?: CceRepository[] /* repositories 항목에 대응하는 값을 지정한다 */
  ready: boolean /* 준비 여부 항목에 대응하는 값을 지정한다 */
  web16_ready?: boolean /* web16_ready 항목에 대응하는 값을 지정한다 */
  targets: AuditTarget[] /* 대상 목록 항목에 대응하는 값을 지정한다 */
  scopes?: { id: ScanScope; label: string; service: string | null }[] /* scopes 항목에 대응하는 값을 지정한다 */
  checks?: CceCheck[] /* 검사 목록 항목에 대응하는 값을 지정한다 */
} /* Catalog의 처리 범위를 닫는다 */
export type Verdict = 'pass' | 'fail' | 'unknown' /* 점검 API에서 사용할 Verdict 타입을 정의한다 */
export type Assessment = 'automatic' | 'manual' | 'not_applicable' | 'error' /* 점검 API에서 사용할 Assessment 타입을 정의한다 */
export type FixDescription = { /* 점검 API에서 사용할 FixDescription 타입을 정의한다 */
  mode: 'auto' | 'manual' /* 실행 모드 항목에 대응하는 값을 지정한다 */
  description: string /* 설명 항목에 대응하는 값을 지정한다 */
  impact: string /* impact 항목에 대응하는 값을 지정한다 */
  requires_consent: boolean /* requires_consent 항목에 대응하는 값을 지정한다 */
  commands: { kind: 'apply' | 'rollback' | 'reference' | 'describe'; text: string; platform?: string | null }[] /* 명령 목록 항목에 대응하는 값을 지정한다 */
  inputs: { name: string; format: string; description: string; example: unknown; required: boolean }[] /* 입력값 항목에 대응하는 값을 지정한다 */
} /* FixDescription의 처리 범위를 닫는다 */
export type FixResult = { /* 점검 API에서 사용할 FixResult 타입을 정의한다 */
  outcome: string /* outcome 항목에 대응하는 값을 지정한다 */
  reason_code?: string | null /* 사유 코드 항목에 대응하는 값을 지정한다 */
  consent_required?: boolean /* consent_required 항목에 대응하는 값을 지정한다 */
  consent_flag?: string | null /* consent_flag 항목에 대응하는 값을 지정한다 */
  backup_id?: string | null /* 백업 ID 항목에 대응하는 값을 지정한다 */
  plan: string[] /* 계획 항목에 대응하는 값을 지정한다 */
  changed: boolean /* 변경된 항목에 대응하는 값을 지정한다 */
  message: string /* 메시지 항목에 대응하는 값을 지정한다 */
  before: { status: Verdict; evidence: string } | null /* 변경 전 항목에 대응하는 값을 지정한다 */
  after: { status: Verdict; evidence: string } | null /* 변경 후 항목에 대응하는 값을 지정한다 */
} /* FixResult의 처리 범위를 닫는다 */
export type FixJob = { /* 점검 API에서 사용할 FixJob 타입을 정의한다 */
  code: string
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  source_id: string /* 원본 ID 항목에 대응하는 값을 지정한다 */
  operation: 'preview' | 'apply' | 'rollback' /* operation 항목에 대응하는 값을 지정한다 */
  queue_position?: number | null
  stage?: 'preview' | 'verifying' | 'applying' | 'rollback' | null
  recheck_id?: string | null
  recheck_state?: 'queued' | 'running' | 'succeeded' | 'failed' | null
  state: 'queued' | 'running' | 'ready' | 'failed' | 'succeeded' /* 상태 항목에 대응하는 값을 지정한다 */
  preview: FixResult | null /* 미리보기 항목에 대응하는 값을 지정한다 */
  result: FixResult | null /* 결과 항목에 대응하는 값을 지정한다 */
  backup_id: string | null /* 백업 ID 항목에 대응하는 값을 지정한다 */
  error: string | null /* 오류 항목에 대응하는 값을 지정한다 */
} /* FixJob의 처리 범위를 닫는다 */
export type FindingGuide = { /* 점검 API에서 사용할 FindingGuide 타입을 정의한다 */
  edition?: number | null /* edition 항목에 대응하는 값을 지정한다 */
  page?: number | null /* 페이지 항목에 대응하는 값을 지정한다 */
  severity?: '상' | '중' | '하' | null /* severity 값에 표시할 문구를 연결한다 */
  category: string /* category 항목에 대응하는 값을 지정한다 */
  check: string /* 검사 항목에 대응하는 값을 지정한다 */
  remediation: string /* remediation 항목에 대응하는 값을 지정한다 */
  method: 'automatic' | 'manual' /* method 항목에 대응하는 값을 지정한다 */
  script?: boolean /* 스크립트 항목에 대응하는 값을 지정한다 */
  remediable?: boolean /* remediable 항목에 대응하는 값을 지정한다 */
  fix_revision?: string | null /* 조치 리비전 항목에 대응하는 값을 지정한다 */
  fix?: FixDescription | null /* 조치 항목에 대응하는 값을 지정한다 */
} /* FindingGuide의 처리 범위를 닫는다 */
export type DbmsRole = 'writer' | 'streaming' /* 점검 API에서 사용할 DbmsRole 타입을 정의한다 */
export type CheckObservation = { /* 점검 API에서 사용할 CheckObservation 타입을 정의한다 */
  target: string /* 대상 항목에 대응하는 값을 지정한다 */
  current: string /* 현재 항목에 대응하는 값을 지정한다 */
  expected: string | null /* 예상 항목에 대응하는 값을 지정한다 */
  ok: boolean | null /* ok 항목에 대응하는 값을 지정한다 */
  decisive: boolean /* decisive 항목에 대응하는 값을 지정한다 */
  note: string | null /* note 항목에 대응하는 값을 지정한다 */
} /* CheckObservation의 처리 범위를 닫는다 */
export type FixSnippetLanguage = 'sql' | 'ini' | 'json' | 'shell' /* 점검 API에서 사용할 FixSnippetLanguage 타입을 정의한다 */
export type FixSnippet = { /* 점검 API에서 사용할 FixSnippet 타입을 정의한다 */
  language: FixSnippetLanguage /* language 항목에 대응하는 값을 지정한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  lines: string[] /* 줄 목록 항목에 대응하는 값을 지정한다 */
} /* FixSnippet의 처리 범위를 닫는다 */
export type Finding = { /* 점검 API에서 사용할 Finding 타입을 정의한다 */
  code: string /* 코드 항목에 대응하는 값을 지정한다 */
  scope: string /* 범위 항목에 대응하는 값을 지정한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  status: Verdict /* 상태 항목에 대응하는 값을 지정한다 */
  assessment?: Assessment | null /* assessment 항목에 대응하는 값을 지정한다 */
  evidence: string /* 판정 근거 항목에 대응하는 값을 지정한다 */
  remedy?: 'enable_auditd' | null /* remedy 항목에 대응하는 값을 지정한다 */
  guide?: FindingGuide | null /* guide 항목에 대응하는 값을 지정한다 */
  checked_at?: string | null /* 확인 시각 항목에 대응하는 값을 지정한다 */
  fix_candidates?: string[] /* fix_candidates 항목에 대응하는 값을 지정한다 */
  verdict_reason?: string | null /* verdict_reason 항목에 대응하는 값을 지정한다 */
  observations?: CheckObservation[] /* 관측 목록 항목에 대응하는 값을 지정한다 */
  fix_snippet?: FixSnippet | null /* fix_snippet 항목에 대응하는 값을 지정한다 */
} /* Finding의 처리 범위를 닫는다 */
export type AuditRun = { /* 점검 API에서 사용할 AuditRun 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  node_id: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  node_name: string /* 노드 이름 항목에 대응하는 값을 지정한다 */
  revision: string /* 리비전 항목에 대응하는 값을 지정한다 */
  audit_scope?: AuditScope /* 점검 범위 항목에 대응하는 값을 지정한다 */
  kind: 'scan' | 'repair' /* 유형 항목에 대응하는 값을 지정한다 */
  queue_position?: number | null
  recheck_code?: string | null
  state: 'queued' | 'running' | 'succeeded' | 'failed' /* 상태 항목에 대응하는 값을 지정한다 */
  requested_at: string /* 요청 시각 항목에 대응하는 값을 지정한다 */
  started_at: string | null /* 시작 시각 항목에 대응하는 값을 지정한다 */
  finished_at: string | null /* 종료 시각 항목에 대응하는 값을 지정한다 */
  error: string | null /* 오류 항목에 대응하는 값을 지정한다 */
  web16_plan_id?: string | null /* web16_plan_id 항목에 대응하는 값을 지정한다 */
  progress?: { stage: 'discovering' | 'staging' | 'checking' | 'collecting'; scopes: CceScope[]; codes: string[]; platform?: string | null } | null /* 진행률 항목에 대응하는 값을 지정한다 */
} /* AuditRun의 처리 범위를 닫는다 */
export type AuditDetail = AuditRun & { /* 점검 API에서 사용할 AuditDetail 타입을 정의한다 */
  snapshot_available?: boolean | null
  report: { /* 보고서 항목에 대응하는 값을 지정한다 */
    source_revisions?: Partial<Record<CceRepository['id'], string>>
    platform: { label: string }; address?: string | null; services: { name: string; unit: string }[]; findings: Finding[] /* platform 항목에 대응하는 값을 지정한다 */
    dbms_role?: DbmsRole | null /* DBMS 역할 항목에 대응하는 값을 지정한다 */
  } | null /* AuditDetail의 처리 단계를 마친다 */
} /* AuditDetail의 처리 범위를 닫는다 */

export type Web16Change = { /* 점검 API에서 사용할 Web16Change 타입을 정의한다 */
  file: string /* 파일 항목에 대응하는 값을 지정한다 */
  directive: string /* directive 항목에 대응하는 값을 지정한다 */
  edits: number /* edits 항목에 대응하는 값을 지정한다 */
  before: { status: Verdict; evidence: string } /* 변경 전 항목에 대응하는 값을 지정한다 */
  message: string /* 메시지 항목에 대응하는 값을 지정한다 */
} /* Web16Change의 처리 범위를 닫는다 */

export const pendingRun = (run: AuditRun) => run.state === 'queued' || run.state === 'running' /* 점검 API에서 사용할 대기 중인 실행 함수를 정의한다 */

export const auditScopeLabels = { auto: '서버별 자동 선택', linux: 'Unix', nginx: 'Web · Nginx', postgresql: 'DB · PostgreSQL' } satisfies Record<ScanScope, string> /* 점검 API의 점검 범위 라벨 목록을 정한다 */

export function catalogHasChecks(catalog: Catalog | undefined, scope: AuditScope = 'auto') { /* 카탈로그, 범위를 받아 점검 API의 catalogHasChecks 작업을 처리한다 */
  if (!catalog?.ready || scope === 'fastapi') return false /* 카탈로그 조건에 해당하면 여기서 결과를 반환한다 */
  return catalog.checks?.some((check) => scope === 'auto' || check.scope === scope) /* 점검 API의 조건 충족 여부를 반환한다 */
    ?? (scope === 'auto' || Boolean(catalog.scopes?.some(({ id }) => id === scope))) /* 점검 API 조건이 참일 때 사용할 값을 정한다 */
} /* catalogHasChecks의 처리 범위를 닫는다 */

export function selectedCceScopes(scope: ScanScope, services: string[]): CceScope[] { /* 범위, 서비스 목록을 받아 점검 API의 selectedCceScopes 작업을 처리한다 */
  if (scope !== 'auto') return [scope] /* 자동 조건에 해당하면 여기서 결과를 반환한다 */
  const scopes: CceScope[] = ['linux'] /* 점검 API의 scopes을 정한다 */
  if (services.includes('Nginx')) scopes.push('nginx') /* services.includes 조건에 따라 점검 API 처리를 나눈다 */
  if (services.includes('PostgreSQL')) scopes.push('postgresql') /* services.includes 조건에 따라 점검 API 처리를 나눈다 */
  return scopes /* scopes을 호출부에 반환한다 */
} /* selectedCceScopes의 처리 범위를 닫는다 */

export function auditScopeLabel(catalog?: Catalog, scope: AuditScope = 'auto') { /* 카탈로그, 범위를 받아 점검 API의 auditScopeLabel 작업을 처리한다 */
  return catalog?.scopes?.find(({ id }) => id === scope)?.label ?? (scope === 'fastapi' ? 'FastAPI' : auditScopeLabels[scope]) /* 점검 API의 조건 충족 여부를 반환한다 */
} /* auditScopeLabel의 처리 범위를 닫는다 */

async function auditRequest<T>(path: string, options?: RequestInit): Promise<T> { /* 경로, 옵션을 받아 점검 API의 auditRequest 작업을 처리한다 */
  return requestJson<T>(scopedApi(`/api/audit${path}`), '점검 API에 연결하지 못했습니다.', options) /* 점검 API 처리 결과를 호출부에 반환한다 */
} /* auditRequest의 처리 범위를 닫는다 */

function post<T>(path: string, body: object = {}, signal?: AbortSignal) { /* 경로, 본문을 받아 점검 API의 post 작업을 처리한다 */
  return auditRequest<T>(path, { ...jsonPost(body), signal }) /* 점검 API 처리 결과를 호출부에 반환한다 */
} /* post의 처리 범위를 닫는다 */

export const getCatalog = (signal: AbortSignal) => auditRequest<Catalog>('/catalog', { signal }) /* 점검 API에서 사용할 getCatalog 함수를 정의한다 */
export const syncCatalog = (source?: { repository: CceRepository['id']; branch: string }, signal?: AbortSignal) => /* 점검 API에서 사용할 syncCatalog 함수를 정의한다 */
  post<Catalog>('/catalog/sync', source ?? {}, signal) /* post을 syncCatalog 처리에 사용한다 */
export const getAuditRuns = (signal: AbortSignal) => auditRequest<AuditRun[]>('/runs', { signal }) /* 점검 API에서 사용할 getAuditRuns 함수를 정의한다 */

export function scanRequest(scope: ScanScope, active: () => boolean, revision: string) { /* 범위, 활성을 받아 점검 API의 scanRequest 작업을 처리한다 */
  const path = scopedApi('/api/audit/runs') /* scopedApi 호출 결과를 경로 값으로 사용한다 */
  return (nodeIds: string[]) => { /* 점검 API 처리 결과를 호출부에 반환한다 */
    if (!active() || path !== scopedApi('/api/audit/runs')) throw new Error('선택한 VPC가 변경됐습니다.') /* 활성 값이 비교 기준과 일치하는지 확인한다 */
    return requestJson<AuditRun[]>(path, '점검 API에 연결하지 못했습니다.', jsonPost({ /* 점검 API 처리 결과를 호출부에 반환한다 */
      node_ids: nodeIds, revision, ...(scope === 'auto' ? {} : { audit_scope: scope }), /* 노드 ID 목록 항목에 대응하는 값을 지정한다 */
    })) /* scanRequest의 처리 범위를 닫는다 */
  } /* scanRequest의 처리 범위를 닫는다 */
} /* scanRequest의 처리 범위를 닫는다 */

export const getAuditReport = (id: string, signal: AbortSignal) => auditRequest<AuditDetail>(`/runs/${encodeURIComponent(id)}`, { signal }) /* 점검 API에서 사용할 getAuditReport 함수를 정의한다 */
export const requestRepair = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/repair`) /* 점검 API에서 사용할 requestRepair 함수를 정의한다 */
export const requestRecheck = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/recheck`) /* 점검 API에서 사용할 requestRecheck 함수를 정의한다 */
const fixPath = (node: string, code: string) => `/fixes/${encodeURIComponent(node)}/${encodeURIComponent(code)}` /* 점검 API에서 사용할 조치 경로 함수를 정의한다 */
export const getFixJob = (node: string, code: string, signal: AbortSignal) => /* 점검 API에서 사용할 getFixJob 함수를 정의한다 */
  auditRequest<FixJob | null>(fixPath(node, code), { signal }) /* 점검 요청을 getFixJob 처리에 사용한다 */
export const requestFixJob = (node: string, code: string, operation: FixJob['operation'], body: object) => /* 점검 API에서 사용할 요청 조치 작업 함수를 정의한다 */
  post<FixJob>(`${fixPath(node, code)}/${operation}`, body) /* post을 requestFixJob 처리에 사용한다 */

export function useAuditCatalog(active: boolean, syncOnEntry = false, scope?: string) { /* 점검 API에서 점검 카탈로그를 관리한다 */
  const visible = usePageVisible() /* 점검 API에서 표시 여부를 관리할 훅을 호출한다 */
  const [state, setState] = useState<{ catalog?: Catalog; error?: string }>({}) /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */
  const [request, setRequest] = useState(0) /* 요청을 화면 상태로 두고 갱신 함수를 받는다 */
  const [syncing, setSyncing] = useState(false) /* syncing을 화면 상태로 두고 갱신 함수를 받는다 */
  const [syncError, setSyncError] = useState<string>() /* syncError을 화면 상태로 두고 갱신 함수를 받는다 */
  const syncedRequest = useRef<number | undefined>(undefined) /* 렌더링 사이에 attemptedSync를 보관할 참조를 만든다 */
  const catalogVersion = useRef(0) /* 렌더링 사이에 카탈로그 버전을 보관할 참조를 만든다 */

  useEffect(() => { /* 점검 API 상태와 외부 동작을 동기화한다 */
    if (!active) { /* 활성 조건이 성립하지 않는 경우를 처리한다 */
      syncedRequest.current = undefined /* attemptedSync.current을 거짓으로 설정한다 */
      setState({}) /* 상태를 새 상태로 갱신한다 */
      setSyncing(false) /* Syncing을 새 상태로 갱신한다 */
      setSyncError(undefined) /* SyncError을 새 상태로 갱신한다 */
      return /* 점검 API 처리를 여기서 끝낸다 */
    } /* useAuditCatalog의 처리 범위를 닫는다 */

    if (!visible) { /* 표시 여부 조건이 성립하지 않는 경우를 처리한다 */
      setSyncing(false) /* Syncing을 새 상태로 갱신한다 */
      return /* 점검 API 처리를 여기서 끝낸다 */
    } /* useAuditCatalog의 처리 범위를 닫는다 */
    const version = ++catalogVersion.current /* 점검 API의 버전을 정한다 */
    const controller = new AbortController() /* 점검 API 요청을 취소할 제어 객체를 만든다 */
    const obsolete = () => controller.signal.aborted || version !== catalogVersion.current /* 점검 API에서 사용할 obsolete 함수를 정의한다 */
    let timer: number | undefined /* let을 useAuditCatalog 처리에 사용한다 */
    async function load() { /* 점검 API에서 load 작업을 처리한다 */
      if (obsolete()) return /* obsolete 조건에 따라 점검 API 처리를 나눈다 */
      try { /* 점검 API 작업 중 발생할 예외를 이 범위에서 처리한다 */
        let catalog = await getCatalog(controller.signal) /* 비동기 작업을 마친 뒤 카탈로그를 받는다 */
        if (obsolete()) return /* obsolete 조건에 따라 점검 API 처리를 나눈다 */
        if (syncOnEntry && syncedRequest.current !== request && catalog.repositories?.length) { /* syncOnEntry 조건에 따라 점검 API 처리를 나눈다 */
          setState({ catalog }) /* 상태를 새 상태로 갱신한다 */
          setSyncError(undefined)
          setSyncing(true) /* Syncing을 새 상태로 갱신한다 */
          try { /* 점검 API 작업 중 발생할 예외를 이 범위에서 처리한다 */
            catalog = await syncCatalog(undefined, controller.signal) /* 비동기 작업을 마친 뒤 카탈로그를 받는다 */
            // 취소된 요청은 완료로 기록하지 않아 화면을 다시 열었을 때 최신 버전을 확인한다.
            if (!obsolete()) syncedRequest.current = request
          } catch (error) { /* 점검 API에서 처리 중 발생한 오류를 받아 처리한다 */
            if (!obsolete()) { /* obsolete 조건이 성립하지 않는 경우를 처리한다 */
              setSyncError(error instanceof Error ? error.message : 'CCE main 브랜치를 동기화하지 못했습니다.') /* SyncError을 새 상태로 갱신한다 */
            } /* load의 처리 범위를 닫는다 */
          } finally { /* 점검 API 성공 여부와 관계없이 마무리한다 */
            if (!obsolete()) { /* obsolete 조건이 성립하지 않는 경우를 처리한다 */
              setSyncing(false) /* Syncing을 새 상태로 갱신한다 */
            } /* load의 처리 범위를 닫는다 */
          } /* load의 처리 범위를 닫는다 */
        } /* load의 처리 범위를 닫는다 */
        if (!obsolete()) setState({ catalog }) /* obsolete 조건이 성립하지 않는 경우를 처리한다 */
      } catch (error) { /* 점검 API에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!obsolete()) { /* obsolete 조건이 성립하지 않는 경우를 처리한다 */
          setSyncing(false)
          setState({ error: error instanceof Error ? error.message : '점검 설정을 조회하지 못했습니다.' }) /* 상태를 새 상태로 갱신한다 */
          timer = window.setTimeout(load, idleRefreshMs) /* 타이머 타이머로 다음 처리를 예약한다 */
        } /* load의 처리 범위를 닫는다 */
      } /* load의 처리 범위를 닫는다 */
    } /* load의 처리 범위를 닫는다 */
    void load() /* 점검 API 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 점검 API 예약을 취소해 중복 실행을 막는다 */
  }, [active, visible, request, syncOnEntry, scope]) /* 점검 API에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return { /* 점검 API 처리 결과를 호출부에 반환한다 */
    ...state, /* 점검 API에서 앞 단계의 결과에 state, 처리를 이어 간다 */
    syncing, /* syncing을 관련 항목에 포함한다 */
    syncError, /* syncError을 관련 항목에 포함한다 */
    reload: (catalog?: Catalog) => { /* reload 호출에 필요한 인수를 정한다 */
      if (catalog) { /* 카탈로그 조건에 따라 점검 API 처리를 나눈다 */
        catalogVersion.current++ /* 카탈로그 버전을 useAuditCatalog 처리에 사용한다 */
        setState({ catalog }) /* 상태를 새 상태로 갱신한다 */
        setSyncError(undefined) /* SyncError을 새 상태로 갱신한다 */
        setSyncing(false) /* Syncing을 새 상태로 갱신한다 */
        return /* 점검 API 처리를 여기서 끝낸다 */
      } /* useAuditCatalog의 처리 범위를 닫는다 */
      if (syncOnEntry && state.catalog?.repositories?.length) setSyncing(true)
      setRequest((previous) => previous + 1) /* 요청을 새 상태로 갱신한다 */
    }, /* useAuditCatalog의 처리 범위를 닫는다 */
  } /* useAuditCatalog의 처리 범위를 닫는다 */
} /* useAuditCatalog의 처리 범위를 닫는다 */
