import { Check, ChevronDown, FileText, GitCompare, Inbox, Package, Play, RefreshCw, Server, ShieldCheck, Wrench } from 'lucide-react' /* 시연용 점검에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 시연용 점검에 필요한 React 기능을 불러온다 */
import { AuditCheckList, AuditScopeTags } from '../audit/AuditCheckPlan' /* 시연용 점검에 필요한 AuditCheckPlan 모듈을 불러온다 */
import { demoChecks, demoScopeLabels, JOB_STEPS, osForNode, scopesForNode } from './demo' /* 시연용 점검에 필요한 demo 모듈을 불러온다 */
import type { DemoEnvironment, Job, Revision } from './demo' /* demo에서 타입 정보만 가져온다 */
import type { ScanScope } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */

type AuditProps = { /* 시연용 점검에서 사용할 AuditProps 타입을 정의한다 */
  data: DemoEnvironment /* 데이터 항목에 대응하는 값을 지정한다 */
  revision?: Revision /* 리비전 항목에 대응하는 값을 지정한다 */
  onSync: (revision: Revision) => void /* onSync 호출에 필요한 인수를 정한다 */
  targetIds: string[] /* 대상 ID 목록 항목에 대응하는 값을 지정한다 */
  scope: ScanScope /* 범위 항목에 대응하는 값을 지정한다 */
  onScopeChange: (scope: ScanScope) => void /* onScopeChange 호출에 필요한 인수를 정한다 */
  onTargetsChange: (ids: string[]) => void /* onTargetsChange 호출에 필요한 인수를 정한다 */
  job?: Job /* 작업 항목에 대응하는 값을 지정한다 */
  busy: boolean /* 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  onScan: () => void /* onScan 호출에 필요한 인수를 정한다 */
  onViewReport: (id: string) => void /* onViewReport 호출에 필요한 인수를 정한다 */
} /* AuditProps의 처리 범위를 닫는다 */

const stepIcons = { scan: [Server, Package, ShieldCheck, Inbox], recheck: [Wrench, ShieldCheck, GitCompare, FileText], web16: [Wrench, ShieldCheck, Inbox, FileText] } /* 시연용 점검의 stepIcons을 정한다 */

export function Audit({ data, revision, onSync, targetIds, onTargetsChange, scope, onScopeChange, job, busy, onScan, onViewReport }: AuditProps) { /* 시연용 점검의 Audit을 화면에 구성한다 */
  const { revisions, repository } = data.audit /* 시연용 점검의 revisions을 정한다 */
  const environments = ['전체', 'AWS', data.local.id] /* 시연용 점검의 environments을 정한다 */
  const [version, setVersion] = useState(revision?.version ?? revisions[0].version) /* 버전을 화면 상태로 두고 갱신 함수를 받는다 */
  const [environment, setEnvironment] = useState('전체') /* 실행 환경을 화면 상태로 두고 갱신 함수를 받는다 */
  const [syncing, setSyncing] = useState(false) /* syncing을 화면 상태로 두고 갱신 함수를 받는다 */
  const syncTimer = useRef<number | undefined>(undefined) /* 렌더링 사이에 syncTimer을 보관할 참조를 만든다 */
  useEffect(() => () => window.clearTimeout(syncTimer.current), []) /* 시연용 점검 상태와 외부 동작을 동기화한다 */

  const ready = revision?.version === version /* 준비 여부 값을 결정할 조건을 비교한다 */
  const nodes = data.nodes.filter((node) => node.scan && (environment === '전체' || (node.location === data.local.id ? data.local.id : 'AWS') === environment)) /* 노드 목록 조건에 맞는 항목만 남긴다 */
  const allVisibleSelected = nodes.every(({ id }) => targetIds.includes(id)) /* allVisibleSelected 값을 결정할 조건을 비교한다 */
  const steps = JOB_STEPS[job?.kind ?? 'scan'] /* 지정한 위치에서 단계 목록을 읽는다 */
  const reportId = job?.reportId /* 시연용 점검의 보고서 ID를 정한다 */
  const selectedScopes = new Set(data.nodes.filter((node) => targetIds.includes(node.id)).flatMap((node) => scopesForNode(node, scope))) /* selectedScopes 항목의 중복을 없앤다 */
  const plannedChecks = ready ? demoChecks(data).filter((check) => selectedScopes.has(check.scope)) : [] /* plannedChecks 조건에 맞는 항목만 남긴다 */

  function syncScripts() { /* 시연용 점검에서 스크립트 목록을 동기화한다 */
    const chosen = revisions.find((script) => script.version === version) /* chosen 조건을 만족하는 항목을 찾는다 */
    if (!chosen) return /* chosen 조건이 성립하지 않는 경우를 처리한다 */
    setSyncing(true) /* Syncing을 새 상태로 갱신한다 */
    syncTimer.current = window.setTimeout(() => { /* syncTimer.current 타이머로 다음 처리를 예약한다 */
      onSync(chosen) /* 시연용 점검에서 onSync를 호출한다 */
      setSyncing(false) /* Syncing을 새 상태로 갱신한다 */
    }, 450) /* syncScripts의 처리 단계를 마친다 */
  } /* syncScripts의 처리 범위를 닫는다 */

  function toggleVisibleTargets() { /* 시연용 점검에서 표시 여부 대상 목록을 전환한다 */
    const visibleIds = nodes.map(({ id }) => id) /* 각 항목을 변환해 표시 여부 ID 목록을 만든다 */
    const next = allVisibleSelected /* 시연용 점검의 다음을 정한다 */
      ? targetIds.filter((id) => !visibleIds.includes(id)) /* 시연용 점검 조건이 참일 때 사용할 값을 정한다 */
      : [...new Set([...targetIds, ...visibleIds])] /* 시연용 점검 조건이 거짓일 때 사용할 값을 정한다 */
    onTargetsChange(next) /* 시연용 점검에서 onTargetsChange를 호출한다 */
  } /* toggleVisibleTargets의 처리 범위를 닫는다 */

  return ( /* 시연용 점검 처리 결과를 호출부에 반환한다 */
    <div className="page console-audit-page">{/* 시연용 점검 영역을 배치한다 */}
      <header className="page-heading"><h1 tabIndex={-1}>CCE 점검</h1></header>{/* 시연용 점검 머리글을 배치한다 */}
      <div className="console-audit-grid">{/* 시연용 점검 영역을 배치한다 */}
        <div className="col-12 xl:col-7 panel-stack">{/* 시연용 점검 영역을 배치한다 */}
          <section className="card panel" aria-labelledby="script-title">{/* 시연용 점검 구역을 배치한다 */}
            <header className="panel-heading"><h2 id="script-title">Git 점검 스크립트</h2><span className="subtle mono repository">{repository}</span></header>{/* 시연용 점검 머리글을 배치한다 */}
            <div className="panel-body">{/* 시연용 점검 영역을 배치한다 */}
              <div className="sync-controls">{/* 시연용 점검 영역을 배치한다 */}
                <label><span id="release-label">릴리스</span>{/* ‘릴리스’ 입력 안내를 표시한다 */}
                  <span className="select-wrap"><select className="form-control" aria-labelledby="release-label" value={version} onChange={(event) => setVersion(event.target.value)} disabled={busy || syncing}>{/* 시연용 점검 문구를 배치한다 */}
                    {revisions.map((release) => <option key={release.version} value={release.version}>{release.version} · {release.commit}</option>)}{/* revisions을 순서대로 화면에 표시한다 */}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>{/* 시연용 점검 선택 목록을 닫는다 */}
                </label>{/* 시연용 점검 입력 안내를 닫는다 */}
                <button className="btn btn-outline ops-button" type="button" disabled={busy || syncing} onClick={syncScripts}><RefreshCw size={16} aria-hidden="true" />스크립트 동기화</button>{/* ‘스크립트 동기화’ 버튼을 표시한다 */}
              </div>{/* 시연용 점검 영역을 닫는다 */}
              <p role="status" className={ready ? 'sync-ready' : 'subtle'}>{syncing ? '동기화 중' : ready ? `동기화 완료 · ${revision.commit}` : '동기화 필요'}</p>{/* syncing을 문단에 표시한다 */}
            </div>{/* 시연용 점검 영역을 닫는다 */}
          </section>{/* 시연용 점검 구역을 닫는다 */}
          <section className="card panel" aria-labelledby="targets-title">{/* 시연용 점검 구역을 배치한다 */}
            <header className="panel-heading"><h2 id="targets-title">점검 대상</h2><span className="subtle mono">{targetIds.length}대 선택</span></header>{/* ‘점검 대상’ 머리글을 표시한다 */}
            <div className="audit-scope">{/* 시연용 점검 영역을 배치한다 */}
              <label htmlFor="demo-audit-scope">점검 범위</label>{/* ‘점검 범위’ 입력 안내를 표시한다 */}
              <span className="select-wrap"><select id="demo-audit-scope" className="form-control" value={scope} disabled={busy} /* 시연용 점검 문구를 배치한다 */
                onChange={(event) => onScopeChange(event.target.value as ScanScope)}>{/* 시연용 점검에서 입력값이 바뀔 때 상태를 갱신한다 */}
                {Object.entries(demoScopeLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}{/* 시연용 점검에서 사용할 콜백의 입력과 동작을 지정한다 */}
              </select><ChevronDown size={16} aria-hidden="true" /></span>{/* 시연용 점검 선택 목록을 닫는다 */}
            </div>{/* 시연용 점검 영역을 닫는다 */}
            <div className="targets-toolbar">{/* 시연용 점검 영역을 배치한다 */}
              <div className="segments" role="group" aria-label="대상 환경 필터">{/* 시연용 점검 영역을 배치한다 */}
                {environments.map((item) => <button key={item} type="button" aria-pressed={environment === item} onClick={() => setEnvironment(item)}>{item}</button>)}{/* environments을 순서대로 화면에 표시한다 */}
              </div>{/* 시연용 점검 영역을 닫는다 */}
              <button className="btn btn-text ops-button" type="button" disabled={busy} onClick={toggleVisibleTargets}>{allVisibleSelected ? '표시된 노드 해제' : '표시된 노드 선택'}</button>{/* 시연용 점검 작업 버튼을 화면에 배치한다 */}
            </div>{/* 시연용 점검 영역을 닫는다 */}
            <ul className="targets-list" aria-label="Ansible 점검 대상">{/* 시연용 점검 목록을 배치한다 */}
              {nodes.map((node) => { /* 노드 목록을 순서대로 화면에 표시한다 */
                const checked = targetIds.includes(node.id) /* includes 호출 결과를 확인 값으로 사용한다 */
                return <li key={node.id}>{/* 시연용 점검 목록 항목을 배치한다 */}
                  <label className={`target-row ${checked ? 'checked' : ''}`}>{/* 시연용 점검 입력 안내를 배치한다 */}
                    <input type="checkbox" checked={checked} disabled={busy} aria-label={node.id} onChange={() => onTargetsChange(checked ? targetIds.filter((id) => id !== node.id) : [...targetIds, node.id])} />{/* 시연용 점검 입력란을 배치한다 */}
                    <span className="target-id"><strong className="mono">{node.name ?? node.id}</strong><small>{osForNode(node)} · {node.location === data.local.id ? data.local.id : `AWS AZ ${node.location}`}</small></span>{/* node.name를 문구에 표시한다 */}
                    {checked && <AuditScopeTags scopes={scopesForNode(node, scope)} />}{/* 표시 조건에 맞는 시연용 점검 내용만 렌더링한다 */}
                  </label>{/* 시연용 점검 입력 안내를 닫는다 */}
                </li> /* 시연용 점검 목록 항목을 닫는다 */
              })}{/* Audit의 처리 범위를 닫는다 */}
            </ul>{/* 시연용 점검 목록을 닫는다 */}
            <AuditCheckList checks={plannedChecks} />{/* 시연용 점검에서 AuditCheckList을 렌더링한다 */}
            <footer className="run-controls">{/* 시연용 점검 바닥글을 배치한다 */}
              <button className="btn btn-solid ops-button" type="button" aria-label="점검 실행 및 보고서 생성" disabled={!ready || targetIds.length === 0 || busy || syncing} onClick={onScan}><Play size={16} aria-hidden="true" />점검 실행</button>{/* ‘점검 실행’ 버튼을 표시한다 */}
              <p>{busy ? '작업 진행 중' : !ready ? '릴리스 동기화 필요' : targetIds.length === 0 ? '점검 대상 선택 필요' : `대상 ${targetIds.length}대`}</p>{/* 작업 진행 여부를 문단에 표시한다 */}
            </footer>{/* 시연용 점검 바닥글을 닫는다 */}
          </section>{/* 시연용 점검 구역을 닫는다 */}
        </div>{/* 시연용 점검 영역을 닫는다 */}
        <div className="col-12 xl:col-5">{/* 시연용 점검 영역을 배치한다 */}
          <section className="card panel progress-panel" aria-labelledby="job-title">{/* 시연용 점검 구역을 배치한다 */}
            <header className="panel-heading"><h2 id="job-title">실행 진행</h2><span className={`badge tag ${reportId ? 'good' : busy ? 'blue' : 'muted'}`}>{reportId ? '완료' : busy ? '실행 중' : '대기'}</span></header>{/* ‘실행 진행’ 머리글을 표시한다 */}
            <div className="panel-body">{/* 시연용 점검 영역을 배치한다 */}
              {job && <p className="job-meta"><span className="mono">{job.revision.version} · {job.revision.commit}</span><span>{job.kind === 'scan' ? demoScopeLabels[job.scope ?? 'auto'] : '조치 및 재점검'} · {job.targetIds.length}대</span></p>}{/* 표시 조건에 맞는 시연용 점검 내용만 렌더링한다 */}
              <ol className="job-steps" aria-label="작업 진행 단계">{/* 시연용 점검 순서 목록을 배치한다 */}
                {steps.map(({ title, detail }, index) => { /* 단계 목록을 순서대로 화면에 표시한다 */
                  const complete = Boolean(reportId || (job && job.stage > index)) /* complete 값을 결정할 조건을 비교한다 */
                  const active = busy && job?.stage === index /* 활성 값을 결정할 조건을 비교한다 */
                  const Icon = complete ? Check : stepIcons[job?.kind ?? 'scan'][index] /* 조건에 맞춰 아이콘을 선택한다 */
                  return ( /* 시연용 점검 처리 결과를 호출부에 반환한다 */
                    <li key={title} className={complete ? 'complete' : active ? 'active' : ''} aria-current={active ? 'step' : undefined} title={detail}>{/* 시연용 점검 목록 항목을 배치한다 */}
                      <span className="step-number"><Icon size={19} aria-hidden="true" /></span>{/* 시연용 점검의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                      <strong>{title}{complete && <span className="visually-hidden"> 완료</span>}</strong>{/* ‘완료’ 강조 문구를 표시한다 */}
                    </li> /* 시연용 점검 목록 항목을 닫는다 */
                  ) /* Audit의 인수 구성을 마친다 */
                })}{/* Audit의 처리 범위를 닫는다 */}
              </ol>{/* 시연용 점검 순서 목록을 닫는다 */}
              {job && <ul className="audit-demo-targets" aria-label="작업에 적용된 서버와 범위">{/* 표시 조건에 맞는 시연용 점검 내용만 렌더링한다 */}
                {data.nodes.filter((node) => job.targetIds.includes(node.id)).map((node) => <li key={node.id}>{/* 시연용 점검에서 사용할 콜백의 입력과 동작을 지정한다 */}
                  <strong>{node.name ?? node.id}</strong><AuditScopeTags scopes={scopesForNode(node, job.scope)} />{/* node.name를 강조 문구에 표시한다 */}
                </li>)}{/* 시연용 점검 목록 항목을 닫는다 */}
              </ul>}{/* 시연용 점검 목록을 닫는다 */}
              <p className="job-message" role="status">{reportId ? `${reportId} 생성 완료` : job ? `${steps[job.stage].title} 진행 중` : '실행 대기'}</p>{/* 보고서 ID를 문단에 표시한다 */}
              {reportId && <button className="btn btn-outline ops-button full-button" type="button" onClick={() => onViewReport(reportId)}>생성된 보고서 보기</button>}{/* 표시 조건에 맞는 시연용 점검 내용만 렌더링한다 */}
            </div>{/* 시연용 점검 영역을 닫는다 */}
          </section>{/* 시연용 점검 구역을 닫는다 */}
        </div>{/* 시연용 점검 영역을 닫는다 */}
      </div>{/* 시연용 점검 영역을 닫는다 */}
    </div> /* 시연용 점검 영역을 닫는다 */
  ) /* Audit의 인수 구성을 마친다 */
} /* Audit의 처리 범위를 닫는다 */
