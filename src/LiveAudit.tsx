import { ChevronDown, Clock, FileText, Play, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { auditScopeLabel, getCatalog, pendingRun, startScans, syncCatalog, useAuditHistory } from './auditApi'
import type { AuditRun, AuditScope, Catalog } from './auditApi'
import { useServiceHealth } from './serviceHealth'
import { formatDateTime } from './time'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

const states = {
  queued: { label: '대기', tone: 'muted' },
  running: { label: '실행 중', tone: 'blue' },
  succeeded: { label: '보고서 저장', tone: 'good' },
  failed: { label: '실행 실패', tone: 'bad' },
} satisfies Record<AuditRun['state'], { label: string; tone: Tone }>

export function LiveAudit({ nodeId, initialScope = 'auto', onReport }: { nodeId?: string; initialScope?: AuditScope; onReport: (id: string) => void }) {
  const [catalog, setCatalog] = useState<Catalog>()
  const [operation, setOperation] = useState<'sync' | 'scan'>()
  const [error, setError] = useState<string>()
  const [selected, setSelected] = useState<string[]>(nodeId ? [nodeId] : [])
  const [scope, setScope] = useState<AuditScope>(initialScope)
  const history = useAuditHistory()
  const { servicesByNode } = useServiceHealth(Boolean(catalog?.targets.length))

  useEffect(() => {
    const controller = new AbortController()
    getCatalog(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setCatalog(data)
        setSelected((previous) => previous.filter((id) => data.targets.some((target) => target.id === id)))
      })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [])

  const runs = history.runs ?? []
  const busyNodes = new Set(runs.filter(pendingRun).map((run) => run.node_id))
  const missingNode = nodeId && catalog && !catalog.targets.some(({ id }) => id === nodeId)
  const validScope = scope === 'auto' || Boolean(catalog?.scopes?.some(({ id }) => id === scope))

  async function sync() {
    setError(undefined)
    setOperation('sync')
    try {
      const data = await syncCatalog()
      setCatalog(data)
      setSelected((previous) => previous.filter((id) => data.targets.some((target) => target.id === id)))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '스크립트 동기화에 실패했습니다.')
    } finally {
      setOperation(undefined)
    }
  }

  async function scan() {
    setError(undefined)
    setOperation('scan')
    try {
      await startScans(selected, scope)
      setSelected([])
      history.reload()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '점검을 요청하지 못했습니다.')
    } finally {
      setOperation(undefined)
    }
  }

  return (
    <div className="page">
      <header className="page-heading"><h1 tabIndex={-1}>CCE 점검</h1></header>
      {error && <p className="card panel panel-body" role="alert">{error}</p>}
      <div className="row g-3">
        <div className="col-12 xl:col-6 panel-stack">
          <section className="card panel" aria-labelledby="live-catalog-title">
            <header className="panel-heading"><h2 id="live-catalog-title">Git 점검 스크립트</h2></header>
            <div className="panel-body audit-catalog">
              <p className="subtle" role="status">
                {operation === 'sync' ? '동기화 중' : catalog ? catalog.ready ? '동기화 완료' : '동기화 필요' : error ? '점검 설정 필요' : '점검 설정 조회 중'}
                {catalog && <code title={catalog.revision}> · {catalog.revision.slice(0, 12)}</code>}
              </p>
              <button className="btn btn-outline ops-button" type="button" disabled={!catalog || Boolean(operation)} onClick={() => void sync()}><RefreshCw size={16} aria-hidden="true" />스크립트 동기화</button>
            </div>
          </section>
          <section className="card panel" aria-labelledby="live-targets-title">
            <header className="panel-heading"><h2 id="live-targets-title">점검 대상</h2><span className="subtle mono">{selected.length}대 선택</span></header>
            {missingNode && <p className="panel-body subtle" role="status">선택한 노드의 점검 등록을 확인하세요.</p>}
            {catalog?.scopes?.length ? <div className="audit-scope">
              <label htmlFor="audit-scope">점검 범위</label>
              <span className="select-wrap"><select id="audit-scope" className="form-control" value={scope} disabled={Boolean(operation)} onChange={(event) => {
                const next = catalog.scopes?.find(({ id }) => id === event.target.value)
                if (next) setScope(next.id)
              }}>
                {!validScope && <option value={scope} disabled>점검 범위를 다시 선택하세요</option>}
                {catalog.scopes.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
              </select><ChevronDown size={16} aria-hidden="true" /></span>
            </div> : null}
            {catalog?.targets.length ? (
              <ul className="targets-list" aria-label="등록된 점검 대상">
                {catalog.targets.map((target) => {
                  const checked = selected.includes(target.id)
                  const observed = (servicesByNode.get(target.id) ?? []).filter(({ name, kind }) =>
                    kind !== 'collector' && catalog.scopes?.some(({ service }) => service === name),
                  )
                  return (
                    <li key={target.id}>
                      <label className={`target-row ${checked ? 'checked' : ''}`}>
                        <input type="checkbox" checked={checked} aria-label={target.name}
                          disabled={Boolean(operation) || (!checked && (busyNodes.has(target.id) || selected.length >= 10))}
                          onChange={() => setSelected((previous) => checked ? previous.filter((id) => id !== target.id) : [...previous, target.id])} />
                        <span className="target-id"><strong>{target.name}</strong><small className="mono">{target.id}</small></span>
                        {observed.length > 0 && <span className="tag-list audit-observed">{observed.map(({ name }) => <span key={name} className="badge tag muted">{name}</span>)}</span>}
                        {busyNodes.has(target.id) && <span className="badge tag blue">작업 진행 중</span>}
                      </label>
                    </li>
                  )
                })}
              </ul>
            ) : <p className="panel-body subtle">등록된 점검 대상 없음</p>}
            <footer className="run-controls">
              <button className="btn btn-solid ops-button" type="button" disabled={!catalog?.ready || !validScope || !selected.length || selected.some((id) => busyNodes.has(id)) || Boolean(operation)}
                onClick={() => void scan()}><Play size={16} aria-hidden="true" />점검 실행</button>
            </footer>
          </section>
        </div>
        <div className="col-12 xl:col-6">
          <section className="card panel" aria-labelledby="live-job-title">
            <header className="panel-heading">
              <h2 id="live-job-title"><Clock size={16} aria-hidden="true" />실행 이력</h2>
              <button type="button" className="btn btn-text ops-button" onClick={history.reload}><RefreshCw size={14} aria-hidden="true" />다시 조회</button>
            </header>
            {history.error && <p className="panel-body subtle" role="alert">{history.error}</p>}
            {runs.length ? (
              <ul className="audit-job-list" aria-live="polite">
                {runs.map((run) => {
                  const status = states[run.state]
                  const scopeName = auditScopeLabel(catalog, run.audit_scope)
                  const task = run.kind === 'repair' ? '조치 및 재점검' : run.previous_id ? `재점검 · ${scopeName}` : scopeName
                  return (
                    <li key={run.id}>
                      <div><strong>{run.node_name}</strong><small>{task} · {formatDateTime(Date.parse(run.requested_at))}</small>
                        {run.error && <small className="audit-job-error">{run.error}</small>}
                      </div>
                      <span className={`badge tag ${status.tone}`}><StatusMark tone={status.tone} />{status.label}</span>
                      {run.state === 'succeeded' && <button type="button" className="btn btn-text ops-button" onClick={() => onReport(run.id)} aria-label={`${run.node_name} 보고서 보기`}><FileText size={16} aria-hidden="true" />보기</button>}
                    </li>
                  )
                })}
              </ul>
            ) : !history.error && <p className="panel-body subtle">{history.runs ? '실행한 점검 없음' : '실행 이력 조회 중'}</p>}
          </section>
        </div>
      </div>
    </div>
  )
}
