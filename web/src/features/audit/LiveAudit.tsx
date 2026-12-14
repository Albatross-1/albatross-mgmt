import { Activity, ChevronDown, FileText, GitBranch, ListChecks, LoaderCircle, Play, RefreshCw } from 'lucide-react'
import { useEffect, useLayoutEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { LoadingRows } from '../../components/PanelLoading'
import { RecordPager } from '../../components/RecordPager'
import { paginate } from '../../components/pagination'
import { useAuditRuns } from './AuditRunsProvider'
import { auditStages as stages } from './auditBatch'
import { AuditCheckList, AuditScopeTags } from './AuditCheckPlan'
import { auditScopeLabel, catalogHasChecks, pendingRun, selectedCceScopes, syncCatalog, useAuditCatalog } from './auditApi'
import type { AuditRun, AuditScope, CceRepository, CceScope, ScanScope } from './auditApi'
import { healthForVpc, useServiceHealth } from '../../observations/serviceHealth'
import { fetchAwsInventory } from '../../observations/awsInventory'
import { startPolling } from '../../observations/polling'
import type { ManagedStack } from '../stacks/stackScope'
import { auditTargetsForScope } from './auditTargets.ts'
import { formatDateTime } from '../../utils/time'
import { StatusMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'
import './liveAudit.css'

const targetsPerPage = 6
const runsPerPage = 5

const states = {
  queued: { label: '대기', tone: 'muted' },
  running: { label: '실행 중', tone: 'blue' },
  succeeded: { label: '보고서 저장', tone: 'good' },
  failed: { label: '실행 오류', tone: 'bad' },
} satisfies Record<AuditRun['state'], { label: string; tone: Tone }>

const repositoryScopes = { unix: 'linux', web: 'nginx', dbms: 'postgresql' } satisfies Record<CceRepository['id'], CceScope>

export function LiveAudit({ stackSelector, stack, nodeId, initialScope = 'auto', onReport }: {
  stackSelector?: ReactNode; stack?: ManagedStack; nodeId?: string; initialScope?: AuditScope; onReport: (nodeId: string) => void
}) {
  const { catalog, error: catalogError, syncing, syncError, reload: reloadCatalog } = useAuditCatalog(true, true)
  const [operation, setOperation] = useState<'sync' | 'scan'>()
  const [error, setError] = useState<string>()
  const [repositoryChoice, setRepositoryChoice] = useState<CceRepository['id']>('unix')
  const [branchDraft, setBranchDraft] = useState<string>()
  const [picked, setSelected] = useState<string[]>(nodeId ? [nodeId] : [])
  const [scope, setScope] = useState<ScanScope>(initialScope === 'fastapi' ? 'auto' : initialScope)
  const jobs = useAuditRuns()
  const [targetPage, setTargetPage] = useState<number>()
  const [runPage, setRunPage] = useState(0)
  const { servicesByNode, error: serviceError } = healthForVpc(useServiceHealth(Boolean(catalog?.targets.length), stack?.stack_id), stack?.vpc_id ?? undefined)
  const serviceScope = scope === 'nginx' || scope === 'postgresql'
  const [inventory, setInventory] = useState<{ roles: Map<string, string>; error?: true }>()
  const stackId = stack?.stack_id
  const vpcId = stack?.vpc_id

  useEffect(() => {
    if (!serviceScope || !stackId) return
    return startPolling(async (signal) => {
      try {
        const next = await fetchAwsInventory(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId)
        if (signal.aborted) return
        if ((next.stack_id && next.stack_id !== stackId) || (vpcId && next.vpc?.id !== vpcId)) {
          setInventory((previous) => ({ roles: previous?.roles ?? new Map(), error: true }))
          return 15_000
        }
        setInventory({ roles: new Map(next.instances.flatMap(({ id, role }) => role ? [[id, role]] : [])) })
        return 30_000
      } catch {
        if (signal.aborted) return
        setInventory((previous) => ({ roles: previous?.roles ?? new Map(), error: true }))
        return 15_000
      }
    }).stop
  }, [serviceScope, stackId, vpcId])

  useEffect(() => {
    if (catalog) setSelected((previous) => previous.filter((id) => catalog.targets.some((target) => target.id === id)))
  }, [catalog])

  const runs = jobs.runs ?? []
  const latestByNode = new Map<string, AuditRun>()
  for (const run of runs) {
    if (!latestByNode.has(run.node_id)) latestByNode.set(run.node_id, run)
  }
  const latestRuns = [...latestByNode.values()]
  const { resultFocus, clearResultFocus } = jobs
  const focusIndex = resultFocus?.runId ? latestRuns.findIndex((run) => run.id === resultFocus.runId) : -1
  const focusedPage = focusIndex >= 0 ? Math.floor(focusIndex / runsPerPage) : undefined
  const pagedRuns = paginate(latestRuns, focusedPage ?? runPage, runsPerPage)

  useLayoutEffect(() => {
    if (!resultFocus || (resultFocus.runId && !jobs.runs && !jobs.error)) return
    const row = focusIndex >= 0 && document.getElementById('audit-run-' + resultFocus.runId)
    const target = row || document.getElementById('live-job-title')
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'center' })
    if (focusedPage !== undefined) setRunPage(focusedPage)
    clearResultFocus()
  }, [resultFocus, focusIndex, focusedPage, jobs.runs, jobs.error, clearResultFocus])

  const completedNodes = new Set(runs.filter(({ state }) => state === 'succeeded').map(({ node_id }) => node_id))
  const busyNodes = new Set(runs.filter(pendingRun).map((run) => run.node_id))
  const targets = catalog?.targets ?? []
  const roles = inventory?.roles ?? new Map<string, string>()
  const visibleTargets = auditTargetsForScope(targets, scope, roles, servicesByNode)
  const visibleIds = new Set(visibleTargets.map(({ id }) => id))
  const selected = picked.filter((id) => visibleIds.has(id))
  const selectedIds = new Set(selected)
  const selectionBlocked = selected.some((id) => busyNodes.has(id))
  const targetIndex = nodeId ? visibleTargets.findIndex(({ id }) => id === nodeId) : -1
  const pagedTargets = paginate(visibleTargets, targetPage ?? Math.floor(Math.max(0, targetIndex) / targetsPerPage), targetsPerPage)
  const available = visibleTargets.filter(({ id }) => !busyNodes.has(id)).map(({ id }) => id)
  const clearSelection = selected.length > 0 && available.every((id) => selectedIds.has(id))
  const missingNode = nodeId && catalog && !catalog.targets.some(({ id }) => id === nodeId)
  const validScope = scope === 'auto' || Boolean(catalog?.scopes?.some(({ id }) => id === scope))
  const scopeAvailable = validScope && catalogHasChecks(catalog, scope)
  const emptyScope = validScope && catalog?.checks?.some((check) => scope === 'auto' || check.scope === scope) === false
  const repositories = catalog?.repositories ?? []
  const repository = repositories.find(({ id }) => id === repositoryChoice) ?? repositories[0]
  const branches = repository?.branches ?? []
  const source = repository?.source
  const revision = source?.revision ?? (repository ? undefined : catalog?.revision)
  const branchChoice = branchDraft ?? source?.branch ?? ''
  const branch = branches.includes(branchChoice) ? branchChoice : ''
  const busy = syncing || Boolean(operation)
  const waitingForCatalog = !catalog && !catalogError && !syncError
  const waitingForRoles = Boolean(serviceScope && stackId && !inventory && !visibleTargets.length)
  const repositoryUnavailable = repository?.branch_status === 'unavailable'
  const emptyBranch = source && repository.branch_status === 'ready' &&
    catalog?.checks?.some((check) => check.scope === repositoryScopes[repository.id] && Boolean(check.script)) === false

  let sourceStatus = catalogError ? '점검 설정 조회 실패' : '점검 설정 조회 중'
  if (catalog) {
    if (repositoryUnavailable) sourceStatus = source ? '저장소 조회 실패 · 마지막 적용 버전 표시' : '저장소 조회 실패'
    else if (source) sourceStatus = '동기화 완료'
    else if (repository) sourceStatus = '적용한 브랜치 없음'
    else sourceStatus = catalog.ready ? '기본 점검 준비됨' : '동기화 필요'
  }

  const sourceTone: Tone = catalogError || syncError || repositoryUnavailable ? 'bad'
    : syncing || operation === 'sync' ? 'blue'
      : source || (!repository && catalog?.ready) ? 'good' : 'muted'
  const sourceLabel = syncing ? 'main 브랜치 확인 중'
    : operation === 'sync' ? '동기화 중'
      : syncError ? '스크립트 동기화 실패' : sourceStatus

  function targetScopes(id: string) {
    const names = (servicesByNode.get(id) ?? []).filter(({ kind }) => kind === 'service').map(({ name }) => name)
    return selectedCceScopes(scope, names)
  }

  const plannedScopes = new Set(selected.flatMap(targetScopes))
  const plannedChecks = (catalog?.checks ?? []).filter((check) => selected.length ? plannedScopes.has(check.scope) : scope === 'auto' || check.scope === scope)

  async function sync() {
    setError(undefined)
    setOperation('sync')
    try {
      const applied = await syncCatalog(repository && branch ? { repository: repository.id, branch } : undefined)
      setBranchDraft(undefined)
      reloadCatalog(applied)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '스크립트 동기화에 실패했습니다.')
    } finally {
      setOperation(undefined)
    }
  }

  async function scan() {
    if (!scopeAvailable || !selected.length || selectionBlocked || busy || !jobs.runs) return
    setError(undefined)
    setOperation('scan')
    try {
      const warning = await jobs.scan(selected, scope)
      setError(warning)
      setRunPage(0)
      setSelected([])
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '점검을 요청하지 못했습니다.')
    } finally {
      setOperation(undefined)
    }
  }

  return (
    <div className="page console-audit-page">
      <header className="page-heading"><h1 tabIndex={-1}>CCE 점검</h1></header>
      {stackSelector}
      {(error || catalogError || syncError) && <p className="card panel panel-body" role="alert">{error ?? catalogError ?? syncError}</p>}
      <div className="console-audit-grid">
        <div className="panel-stack">
          <section className="card panel cce-panel" aria-labelledby="live-catalog-title">
            <header className="panel-heading cce-heading">
              <h2 id="live-catalog-title"><GitBranch size={16} aria-hidden="true" />Git 점검 스크립트</h2>
            </header>
            {waitingForCatalog ? <div className="panel-body cce-catalog" aria-busy="true">
              <LoadingRows label="점검 설정 조회 중" count={3} />
            </div> : <div className="panel-body cce-catalog">
              <div className="cce-source">
                <div className="cce-source-info">
                  {revision ? <><strong>{source ? repository.name + ' / ' + source.branch : '관리 앱 기본 점검'}</strong> <code title={revision}>{revision.slice(0, 12)}</code></>
                    : <span className="subtle">적용 버전 없음</span>}
                </div>
                <span className={'badge tag ' + sourceTone} role="status">
                  <StatusMark tone={sourceTone} icon={sourceTone === 'blue' ? LoaderCircle : undefined} />{sourceLabel}
                </span>
                {emptyBranch && !busy && !syncError && <p className="cce-source-note subtle">이 브랜치에 실행할 점검 스크립트가 없습니다.</p>}
              </div>
              <div className="cce-catalog-controls">
                {repository && <div className="audit-branch-control">
                  <label htmlFor="audit-repository">CCE 저장소</label>
                  <span className="select-wrap"><select id="audit-repository" className="form-control" value={repository.id}
                    disabled={busy} onChange={(event) => {
                      const choice = repositories.find(({ id }) => id === event.target.value)
                      if (choice) {
                        setRepositoryChoice(choice.id)
                        setBranchDraft(undefined)
                        setError(undefined)
                      }
                    }}>
                    {repositories.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>
                </div>}
                {branches.length > 0 && <div className="audit-branch-control">
                  <label htmlFor="audit-branch">Git 브랜치</label>
                  <span className="select-wrap"><select id="audit-branch" className="form-control" value={branch}
                    disabled={busy} onChange={(event) => setBranchDraft(event.target.value)}>
                    <option value="">현재 버전</option>
                    {branches.map((name) => <option key={name} value={name}>{name}</option>)}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>
                </div>}
                <button className="btn btn-outline ops-button" type="button" disabled={!catalog || busy} onClick={() => void sync()}><RefreshCw size={16} aria-hidden="true" />스크립트 동기화</button>
              </div>
            </div>}
          </section>
          <section className="card panel cce-panel" aria-labelledby="live-targets-title">
            <header className="panel-heading cce-heading">
              <h2 id="live-targets-title"><ListChecks size={16} aria-hidden="true" />점검 대상</h2>
              {catalog && <span className="badge tag muted cce-count" role="status">{selected.length} / {visibleTargets.length}대 선택</span>}
            </header>
            {missingNode && <p className="cce-state subtle" role="status">선택한 노드의 점검 등록을 확인하세요.</p>}
            {waitingForCatalog ? <div className="panel-body cce-target-loading" aria-busy="true">
              <LoadingRows label="점검 대상 조회 중" count={targetsPerPage} />
            </div> : <>
              {Boolean(catalog?.scopes?.length) && <div className="audit-scope cce-scope">
                <label htmlFor="audit-scope">점검 범위</label>
                <span className="select-wrap"><select id="audit-scope" className="form-control" value={scope} disabled={busy} onChange={(event) => {
                  const next = catalog?.scopes?.find(({ id }) => id === event.target.value)
                  if (next) {
                    const eligible = new Set(auditTargetsForScope(targets, next.id, roles, servicesByNode).map(({ id }) => id))
                    setSelected((previous) => previous.filter((id) => eligible.has(id)))
                    setTargetPage(0)
                    setScope(next.id)
                    setError(undefined)
                  }
                }}>
                  {!validScope && <option value={scope} disabled>점검 범위를 다시 선택하세요</option>}
                  {catalog?.scopes?.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                </select><ChevronDown size={16} aria-hidden="true" /></span>
              </div>}
              {catalog && scope === 'auto' && <p className="audit-scope-hint subtle">Unix를 기본 점검하고 서버에서 확인한 Nginx·PostgreSQL을 추가로 점검합니다.</p>}
              {visibleTargets.length > 0 && <div className="targets-toolbar cce-target-toolbar">
                <button className="btn btn-text ops-button" type="button" disabled={!jobs.runs || busy || (!available.length && !selected.length)}
                  onClick={() => setSelected(clearSelection ? [] : available)}>
                  {clearSelection ? '선택 해제' : '전체 선택'}
                </button>
                {available.length < visibleTargets.length && <span className="subtle cce-count">진행 중 {visibleTargets.length - available.length}대 제외</span>}
              </div>}
              {visibleTargets.length > 0 ? <>
                <ul className="targets-list cce-targets" aria-label="등록된 점검 대상">
                  {pagedTargets.items.map((target) => {
                    const checked = selectedIds.has(target.id)
                    const running = busyNodes.has(target.id)
                    return (
                      <li key={target.id}>
                        <label className={'target-row cce-target' + (checked ? ' checked' : '')}>
                          <input type="checkbox" checked={checked} aria-label={target.name}
                            disabled={!jobs.runs || busy || (!checked && running)}
                            onChange={() => setSelected((previous) => checked ? previous.filter((id) => id !== target.id) : [...previous, target.id])} />
                          <span className="target-id"><strong>{target.name}</strong><small className="mono">{target.id}</small></span>
                          <span className="cce-target-tags">
                            {(checked || serviceScope) && <AuditScopeTags scopes={targetScopes(target.id)} />}
                            {running && <span className="badge tag blue"><StatusMark tone="blue" />작업 진행 중</span>}
                          </span>
                        </label>
                      </li>
                    )
                  })}
                </ul>
                <RecordPager label="점검 대상" page={pagedTargets.page} pages={pagedTargets.pages} onPage={setTargetPage} />
              </> : waitingForRoles ? <div className="panel-body" aria-busy="true">
                <LoadingRows label="서버 역할 확인 중" count={3} />
              </div> : <p className="cce-state subtle" role="status">{!catalog ? '점검 대상을 확인하지 못했습니다.'
                : !targets.length ? '등록된 점검 대상 없음'
                  : inventory?.error && serviceError ? '서버 역할을 확인하지 못했습니다.'
                    : '이 범위에 확인된 대상 서버가 없습니다.'}</p>}
              <AuditCheckList checks={plannedChecks} label={selected.length ? '선택한 서버의 기본 점검 항목' : '동기화된 점검 항목'} />
              <footer className="run-controls cce-run-controls">
                {catalog && selected.length > 0 && !jobs.runs && <p className="subtle" role="status">점검 상태를 확인한 뒤 실행할 수 있습니다.</p>}
                {selectionBlocked && <p className="subtle" role="status">작업 진행 중인 서버를 선택에서 해제한 뒤 실행하세요.</p>}
                {emptyScope && !busy && !syncError && <p className="subtle" role="status">이 범위에 실행할 점검 항목이 없습니다.</p>}
                <button className="btn btn-solid ops-button" type="button" disabled={!scopeAvailable || !selected.length || selectionBlocked || busy || !jobs.runs}
                  onClick={() => void scan()}><Play size={16} aria-hidden="true" />점검 실행</button>
              </footer>
            </>}
          </section>
        </div>
        <div className="panel-stack">
          <section className="card panel cce-panel" aria-labelledby="live-job-title">
            <header className="panel-heading cce-heading">
              <h2 id="live-job-title" tabIndex={-1}><Activity size={16} aria-hidden="true" />점검 상태</h2>
              <button type="button" className="btn btn-text ops-button" onClick={() => { jobs.reload(); if (!syncing) reloadCatalog() }}><RefreshCw size={14} aria-hidden="true" />다시 조회</button>
            </header>
            {jobs.error && <p className="cce-state subtle" role="alert">{jobs.error}</p>}
            {latestRuns.length ? <>
              <ul className="cce-runs" aria-label="서버별 최근 점검">
                {pagedRuns.items.map((run) => {
                  const status = states[run.state]
                  const scopeName = auditScopeLabel(catalog, run.audit_scope)
                  const task = run.web16_plan_id ? 'WEB-16 적용 및 재점검' : run.kind === 'repair' ? '조치 및 재점검' : scopeName
                  return (
                    <li className="cce-run" key={run.id} id={'audit-run-' + run.id} tabIndex={-1}>
                      <div className="cce-run-heading">
                        <strong>{run.node_name}</strong>
                        <span className={'badge tag ' + status.tone}>
                          <StatusMark tone={status.tone} icon={run.state === 'running' ? LoaderCircle : undefined} />
                          {run.state === 'running' && run.progress ? stages[run.progress.stage] : status.label}
                        </span>
                      </div>
                      <div className="cce-run-meta">
                        <span>{task}</span><time dateTime={run.requested_at}>{formatDateTime(Date.parse(run.requested_at))}</time>
                      </div>
                      <div className="cce-run-detail">
                        {run.progress && <div className="cce-run-summary">
                          {run.progress.platform && <span>{run.progress.platform}</span>}
                          {run.progress.scopes.length > 0 && <>
                            <span className="visually-hidden">실행 범위</span>
                            <AuditScopeTags scopes={run.progress.scopes} />
                          </>}
                          {run.progress.codes.length > 0 && <details className="audit-executed-checks">
                            <summary>적용 항목 {run.progress.codes.length}개</summary>
                            <p className="mono subtle">{run.progress.codes.join(' · ')}</p>
                          </details>}
                        </div>}
                        {run.state === 'running' && run.progress && <ol className="console-audit-steps" aria-label="현재 점검 단계">
                          {Object.entries(stages).map(([step, label]) => <li key={step} aria-current={step === run.progress?.stage ? 'step' : undefined}>
                            <StatusMark tone={step === run.progress?.stage ? 'blue' : 'muted'} />{label}
                          </li>)}
                        </ol>}
                        {run.error && <small className="audit-job-error">{run.error}</small>}
                      </div>
                      {completedNodes.has(run.node_id) && <button type="button" className="btn btn-text ops-button cce-report-link" onClick={() => onReport(run.node_id)} aria-label={`${run.node_name} 현재 보고서 보기`}><FileText size={16} aria-hidden="true" />보기</button>}
                    </li>
                  )
                })}
              </ul>
              <RecordPager label="점검 상태" page={pagedRuns.page} pages={pagedRuns.pages} onPage={setRunPage} />
            </> : !jobs.error && (jobs.runs ? <p className="cce-state subtle">실행한 점검 없음</p>
              : <div className="panel-body cce-runs-loading" aria-busy="true"><LoadingRows label="점검 상태 조회 중" count={runsPerPage} /></div>)}
          </section>
        </div>
      </div>
    </div>
  )
}
