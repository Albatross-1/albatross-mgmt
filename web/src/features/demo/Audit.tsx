import { Check, ChevronDown, FileText, GitCompare, Inbox, Package, Play, RefreshCw, Server, ShieldCheck, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AuditCheckList, AuditScopeTags } from '../audit/AuditCheckPlan'
import { demoChecks, demoScopeLabels, JOB_STEPS, osForNode, scopesForNode } from './demo'
import type { DemoEnvironment, Job, Revision } from './demo'
import type { ScanScope } from '../audit/auditApi'

type AuditProps = {
  data: DemoEnvironment
  revision?: Revision
  onSync: (revision: Revision) => void
  targetIds: string[]
  scope: ScanScope
  onScopeChange: (scope: ScanScope) => void
  onTargetsChange: (ids: string[]) => void
  job?: Job
  busy: boolean
  onScan: () => void
  onViewReport: (id: string) => void
}

const stepIcons = { scan: [Server, Package, ShieldCheck, Inbox], recheck: [Wrench, ShieldCheck, GitCompare, FileText], web16: [Wrench, ShieldCheck, Inbox, FileText] }

export function Audit({ data, revision, onSync, targetIds, onTargetsChange, scope, onScopeChange, job, busy, onScan, onViewReport }: AuditProps) {
  const { revisions, repository } = data.audit
  const environments = ['전체', 'AWS', data.local.id]
  const [version, setVersion] = useState(revision?.version ?? revisions[0].version)
  const [environment, setEnvironment] = useState('전체')
  const [syncing, setSyncing] = useState(false)
  const syncTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(syncTimer.current), [])

  const ready = revision?.version === version
  const nodes = data.nodes.filter((node) => node.scan && (environment === '전체' || (node.location === data.local.id ? data.local.id : 'AWS') === environment))
  const allVisibleSelected = nodes.every(({ id }) => targetIds.includes(id))
  const steps = JOB_STEPS[job?.kind ?? 'scan']
  const reportId = job?.reportId
  const selectedScopes = new Set(data.nodes.filter((node) => targetIds.includes(node.id)).flatMap((node) => scopesForNode(node, scope)))
  const plannedChecks = ready ? demoChecks(data).filter((check) => selectedScopes.has(check.scope)) : []

  function syncScripts() {
    const chosen = revisions.find((script) => script.version === version)
    if (!chosen) return
    setSyncing(true)
    syncTimer.current = window.setTimeout(() => {
      onSync(chosen)
      setSyncing(false)
    }, 450)
  }

  function toggleVisibleTargets() {
    const visibleIds = nodes.map(({ id }) => id)
    const next = allVisibleSelected
      ? targetIds.filter((id) => !visibleIds.includes(id))
      : [...new Set([...targetIds, ...visibleIds])]
    onTargetsChange(next)
  }

  return (
    <div className="page console-audit-page">
      <header className="page-heading"><h1 tabIndex={-1}>CCE 점검</h1></header>
      <div className="console-audit-grid">
        <div className="col-12 xl:col-7 panel-stack">
          <section className="card panel" aria-labelledby="script-title">
            <header className="panel-heading"><h2 id="script-title">Git 점검 스크립트</h2><span className="subtle mono repository">{repository}</span></header>
            <div className="panel-body">
              <div className="sync-controls">
                <label><span id="release-label">릴리스</span>
                  <span className="select-wrap"><select className="form-control" aria-labelledby="release-label" value={version} onChange={(event) => setVersion(event.target.value)} disabled={busy || syncing}>
                    {revisions.map((release) => <option key={release.version} value={release.version}>{release.version} · {release.commit}</option>)}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>
                </label>
                <button className="btn btn-outline ops-button" type="button" disabled={busy || syncing} onClick={syncScripts}><RefreshCw size={16} aria-hidden="true" />스크립트 동기화</button>
              </div>
              <p role="status" className={ready ? 'sync-ready' : 'subtle'}>{syncing ? '동기화 중' : ready ? `동기화 완료 · ${revision.commit}` : '동기화 필요'}</p>
            </div>
          </section>
          <section className="card panel" aria-labelledby="targets-title">
            <header className="panel-heading"><h2 id="targets-title">점검 대상</h2><span className="subtle mono">{targetIds.length}대 선택</span></header>
            <div className="audit-scope">
              <label htmlFor="demo-audit-scope">점검 범위</label>
              <span className="select-wrap"><select id="demo-audit-scope" className="form-control" value={scope} disabled={busy}
                onChange={(event) => onScopeChange(event.target.value as ScanScope)}>
                {Object.entries(demoScopeLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select><ChevronDown size={16} aria-hidden="true" /></span>
            </div>
            <div className="targets-toolbar">
              <div className="segments" role="group" aria-label="대상 환경 필터">
                {environments.map((item) => <button key={item} type="button" aria-pressed={environment === item} onClick={() => setEnvironment(item)}>{item}</button>)}
              </div>
              <button className="btn btn-text ops-button" type="button" disabled={busy} onClick={toggleVisibleTargets}>{allVisibleSelected ? '표시된 노드 해제' : '표시된 노드 선택'}</button>
            </div>
            <ul className="targets-list" aria-label="Ansible 점검 대상">
              {nodes.map((node) => {
                const checked = targetIds.includes(node.id)
                return <li key={node.id}>
                  <label className={`target-row ${checked ? 'checked' : ''}`}>
                    <input type="checkbox" checked={checked} disabled={busy} aria-label={node.id} onChange={() => onTargetsChange(checked ? targetIds.filter((id) => id !== node.id) : [...targetIds, node.id])} />
                    <span className="target-id"><strong className="mono">{node.name ?? node.id}</strong><small>{osForNode(node)} · {node.location === data.local.id ? data.local.id : `AWS AZ ${node.location}`}</small></span>
                    {checked && <AuditScopeTags scopes={scopesForNode(node, scope)} />}
                  </label>
                </li>
              })}
            </ul>
            <AuditCheckList checks={plannedChecks} />
            <footer className="run-controls">
              <button className="btn btn-solid ops-button" type="button" aria-label="점검 실행 및 보고서 생성" disabled={!ready || targetIds.length === 0 || busy || syncing} onClick={onScan}><Play size={16} aria-hidden="true" />점검 실행</button>
              <p>{busy ? '작업 진행 중' : !ready ? '릴리스 동기화 필요' : targetIds.length === 0 ? '점검 대상 선택 필요' : `대상 ${targetIds.length}대`}</p>
            </footer>
          </section>
        </div>
        <div className="col-12 xl:col-5">
          <section className="card panel progress-panel" aria-labelledby="job-title">
            <header className="panel-heading"><h2 id="job-title">실행 진행</h2><span className={`badge tag ${reportId ? 'good' : busy ? 'blue' : 'muted'}`}>{reportId ? '완료' : busy ? '실행 중' : '대기'}</span></header>
            <div className="panel-body">
              {job && <p className="job-meta"><span className="mono">{job.revision.version} · {job.revision.commit}</span><span>{job.kind === 'scan' ? demoScopeLabels[job.scope ?? 'auto'] : '조치 및 재점검'} · {job.targetIds.length}대</span></p>}
              <ol className="job-steps" aria-label="작업 진행 단계">
                {steps.map(({ title, detail }, index) => {
                  const complete = Boolean(reportId || (job && job.stage > index))
                  const active = busy && job?.stage === index
                  const Icon = complete ? Check : stepIcons[job?.kind ?? 'scan'][index]
                  return (
                    <li key={title} className={complete ? 'complete' : active ? 'active' : ''} aria-current={active ? 'step' : undefined} title={detail}>
                      <span className="step-number"><Icon size={19} aria-hidden="true" /></span>
                      <strong>{title}{complete && <span className="visually-hidden"> 완료</span>}</strong>
                    </li>
                  )
                })}
              </ol>
              {job && <ul className="audit-demo-targets" aria-label="작업에 적용된 서버와 범위">
                {data.nodes.filter((node) => job.targetIds.includes(node.id)).map((node) => <li key={node.id}>
                  <strong>{node.name ?? node.id}</strong><AuditScopeTags scopes={scopesForNode(node, job.scope)} />
                </li>)}
              </ul>}
              <p className="job-message" role="status">{reportId ? `${reportId} 생성 완료` : job ? `${steps[job.stage].title} 진행 중` : '실행 대기'}</p>
              {reportId && <button className="btn btn-outline ops-button full-button" type="button" onClick={() => onViewReport(reportId)}>생성된 보고서 보기</button>}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
