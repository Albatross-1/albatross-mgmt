import { ChevronDown, FileText, RefreshCw, Server, Wrench } from 'lucide-react' /* 보고서에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 보고서에 필요한 React 기능을 불러온다 */
import { AuditReportSheet, ReportDetail } from './AuditReportSheet' /* 보고서에 필요한 AuditReportSheet 모듈을 불러온다 */
import { LoadingPanel } from '../../components/PanelLoading' /* 보고서에 필요한 PanelLoading 모듈을 불러온다 */
import { ReportSections } from '../../AppShell' /* 보고서에 필요한 AppShell 모듈을 불러온다 */
import { auditScopeLabel, catalogHasChecks, getAuditReport, pendingRun, requestRecheck, requestRepair, useAuditCatalog } from '../audit/auditApi' /* 보고서에 필요한 auditApi 모듈을 불러온다 */
import { useAuditRuns } from '../audit/AuditRunsProvider' /* 보고서에 필요한 AuditRunsProvider 모듈을 불러온다 */
import type { AuditDetail, AuditScope } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { ReportDownloadButtons } from './ReportDownloadButtons' /* 보고서에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { displayedVerdict, itemAssessment, latestReportsByNode, reportRow, reportVersionAvailable, savedReport, type ReportRow } from './reportDocument' /* 보고서에 필요한 reportDocument 모듈을 불러온다 */
import { FixAction } from '../audit/FixAction' /* 보고서에 필요한 FixAction 모듈을 불러온다 */
import { failedDbPeers, hasCheckObservations, nodeReport } from './checkObservations' /* 보고서에 필요한 checkObservations 모듈을 불러온다 */
import type { NodeReport } from './checkObservations' /* checkObservations에서 타입 정보만 가져온다 */

export function LiveReports({ preferredNodeId, onSelect, onAuditRequested, awaitingVpc }: { /* 보고서의 LiveReports을 화면에 구성한다 */
  awaitingVpc?: boolean
  preferredNodeId?: string /* preferredNodeId 항목에 대응하는 값을 지정한다 */
  onSelect: (nodeId: string) => void /* onSelect 호출에 필요한 인수를 정한다 */
  onAuditRequested: (nodeId: string, scope?: AuditScope) => void /* onAuditRequested 호출에 필요한 인수를 정한다 */
}) { /* LiveReports의 처리 단계를 마친다 */
  const jobs = useAuditRuns() /* 보고서에서 작업 목록을 관리할 훅을 호출한다 */
  const runs = jobs.runs ?? [] /* 보고서의 실행 목록을 정한다 */
  const needsVpc = awaitingVpc && !runs.length // 기존 점검 이력이나 진행 중인 작업은 그대로 표시한다.
  const reports = latestReportsByNode(runs) /* latestReportsByNode 호출 결과를 보고서 목록 값으로 사용한다 */
  const [detail, setDetail] = useState<AuditDetail>() /* 상세 정보를 화면 상태로 두고 갱신 함수를 받는다 */
  // A completed scan on another server must not replace the report being read.
  const selection = reports.find(({ node_id }) => node_id === (preferredNodeId ?? detail?.node_id)) ?? reports[0] /* 선택 정보 조건을 만족하는 항목을 찾는다 */
  const selectedId = selection?.id /* 보고서의 선택한 ID를 정한다 */
  const nodeId = selection?.node_id /* 보고서의 노드 ID를 정한다 */
  const [retry, setRetry] = useState(0) /* retry를 화면 상태로 두고 갱신 함수를 받는다 */
  const { catalog } = useAuditCatalog(Boolean(selectedId), false, selectedId) /* 보고서에서 카탈로그를 관리할 훅을 호출한다 */
  const [loadError, setLoadError] = useState<string>() /* loadError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [action, setAction] = useState<'repair' | 'recheck'>() /* 작업을 화면 상태로 두고 갱신 함수를 받는다 */
  const [actionError, setActionError] = useState<string>() /* 작업 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */

  useEffect(() => { /* 보고서 상태와 외부 동작을 동기화한다 */
    dialog.current?.close() /* 대화상자를 LiveReports 처리에 사용한다 */
    setAuditNode((id) => id === nodeId ? id : undefined)
    setLoadError(undefined) /* LoadError을 새 상태로 갱신한다 */
    setActionError(undefined) /* 작업 오류를 새 상태로 갱신한다 */
    if (!selectedId) return /* 선택한 ID 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 보고서 요청을 취소할 제어 객체를 만든다 */
    getAuditReport(selectedId, controller.signal) /* 보고서에서 getAuditReport을 호출한다 */
      .then((data) => { /* 보고서에서 then을 호출한다 */
        if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        if (data.id !== selectedId || data.node_id !== nodeId || !data.report) { /* data.id 값이 비교 기준과 일치하는지 확인한다 */
          throw new Error('선택한 서버의 점검 결과를 확인할 수 없습니다.') /* 보고서 오류를 호출한 곳에 전달한다 */
        } /* LiveReports의 처리 범위를 닫는다 */
        setDetail(data) /* 상세 정보를 새 상태로 갱신한다 */
      }) /* LiveReports의 처리 범위를 닫는다 */
      .catch((error) => { if (!controller.signal.aborted) setLoadError(error.message) }) /* 보고서에서 catch을 호출한다 */
    return () => controller.abort() /* 이전 보고서 요청을 중단한다 */
  }, [selectedId, nodeId, retry]) /* 보고서에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const selected = detail?.node_id === selection?.node_id ? detail : undefined /* 선택한 값을 결정할 조건을 비교한다 */
  const instanceIds = new Map(catalog?.targets.map(({ id, instance_id }) => [id, instance_id ?? null])) /* 인스턴스 ID 목록 항목을 키별로 관리한다 */
  const report = selected && savedReport(selected, auditScopeLabel(catalog, selected.audit_scope), instanceIds.get(selected.node_id)) /* 보고서 값을 결정할 조건을 비교한다 */
  // 현재 상태 표가 있는 보고서를 읽을 때만 다른 서버의 최신 보고서를 불러와 같은 DBMS 항목을 노드별로 보여 준다.
  const wantsPeers = Boolean(report?.rows.some( /* wantsPeers 조건을 만족하는 항목을 찾는다 */
    (item) => item.scope.toLowerCase() === 'postgresql' && hasCheckObservations(item), /* 보고서 값과 기대값을 비교한다 */
  )) /* LiveReports의 인수 구성을 마친다 */
  const peerRuns = wantsPeers ? reports.filter(({ node_id }) => node_id !== selected?.node_id) : [] /* peerRuns 조건에 맞는 항목만 남긴다 */
  const peerKey = peerRuns.map(({ id }) => id).join(',') /* 각 항목을 변환해 peerKey를 만든다 */
  const [peerDetails, setPeerDetails] = useState<{ key: string; details: AuditDetail[] }>() /* peerDetails을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 보고서 상태와 외부 동작을 동기화한다 */
    if (!peerKey) return /* peerKey 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 보고서 요청을 취소할 제어 객체를 만든다 */
    const ids = peerKey.split(',') /* split 호출 결과를 ID 목록 값으로 사용한다 */
    Promise.allSettled(ids.map((id) => getAuditReport(id, controller.signal))).then((results) => { /* 보고서에서 allSettled를 호출한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      const details = results.flatMap((result, index) => result.status === 'fulfilled' && result.value.id === ids[index] ? [result.value] : []) /* 상세 내역 값을 결정할 조건을 비교한다 */
      setPeerDetails({ key: peerKey, details }) /* PeerDetails을 새 상태로 갱신한다 */
    }) /* LiveReports의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 보고서 요청을 중단한다 */
  }, [peerKey]) /* 보고서에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const loadedPeers = peerKey && peerDetails?.key === peerKey ? peerDetails : undefined /* loadedPeers 값을 결정할 조건을 비교한다 */
  const peers = loadedPeers?.details.flatMap((item) => nodeReport(item, instanceIds.get(item.node_id)) ?? []) as NodeReport[] | undefined /* peers 값을 결정할 조건을 비교한다 */
  const failedPeers = loadedPeers ? failedDbPeers(peerRuns, loadedPeers.details) : undefined /* 조건에 맞춰 failedPeers을 선택한다 */
  const peersPending = Boolean(peerKey) && !loadedPeers /* peersPending 값을 결정할 조건을 비교한다 */
  const loadingRuns = !jobs.runs && !jobs.error /* 로딩 여부 실행 목록 값을 결정할 조건을 비교한다 */
  const latestAttempt = runs.find((run) => run.node_id === selection?.node_id) /* latestAttempt 조건을 만족하는 항목을 찾는다 */
  const hasPendingRun = latestAttempt && pendingRun(latestAttempt) /* hasPendingRun 값을 결정할 조건을 비교한다 */
  const target = catalog?.targets.find(({ id }) => id === selected?.node_id) /* 대상 조건을 만족하는 항목을 찾는다 */
  const pinned = selected && selected.id === selectedId && target && reportVersionAvailable(selected, catalog?.revision)
  const canRecheck = pinned && !hasPendingRun && selected.audit_scope !== 'fastapi' &&
    (selected.snapshot_available === true || catalogHasChecks(catalog, selected.audit_scope))
  // auditd는 별도로 표시하되 서버별 조치 권한과 재점검 경로는 그대로 사용한다.
  const [auditNode, setAuditNode] = useState<string>()
  const auditService = selected?.report?.findings.find(({ code }) => code === 'linux.auditd.service')
  const auditRow = selected && auditService && reportRow(selected.node_id, auditService)
  const canRepair = pinned && !hasPendingRun && target.allow_auditd_repair && auditRow?.status === 'fail' &&
    auditRow.remedy === 'enable_auditd' && !auditRow.guide?.fix

  function renderFix(row: ReportRow) {
    if (!report || !selected) return undefined
    const fix = row.guide?.fix /* 보고서의 조치를 정한다 */
    if (!fix) return undefined /* 조치 값이 있는지 확인한다 */
    if (row.status === 'unknown' && itemAssessment(row) !== 'manual') return undefined /* row.status 값이 있는지 확인한다 */
    if (row.status === 'pass' && fix.mode === 'manual') return undefined /* row.status 값이 있는지 확인한다 */
    const executable = row.guide?.fix_revision && pinned && /* executable 값을 결정할 조건을 비교한다 */
      (row.code !== 'linux.auditd.service' || target.allow_auditd_repair) /* 행을 LiveReports 처리에 사용한다 */
    if (row.status === 'pass' && !executable) return undefined /* row.status 값이 있는지 확인한다 */
    return <FixAction executable={Boolean(executable)} row={row} fix={fix} reportId={report.id} nodeName={selected.node_name} /* 보고서에서 FixAction을 렌더링한다 */
      onRecheck={canRecheck ? () => void submit('recheck') : undefined} /* onRecheck을 하위 컴포넌트에 전달한다 */
      busy={Boolean(hasPendingRun || action || selected.id !== selectedId)} onReportRefresh={jobs.followReport} /> /* 작업 진행 여부를 하위 컴포넌트에 전달한다 */
  }

  function retryRead() { /* 보고서에서 read를 재시도한다 */
    if (jobs.error) jobs.reload() /* jobs.error 조건에 따라 보고서 처리를 나눈다 */
    if (loadError) setRetry((value) => value + 1) /* loadError 조건에 따라 보고서 처리를 나눈다 */
  } /* retryRead의 처리 범위를 닫는다 */

  async function submit(kind: 'repair' | 'recheck') { /* 유형을 받아 보고서의 submit 작업을 처리한다 */
    if (!selected || action || !(kind === 'repair' ? canRepair : canRecheck)) return /* 선택한 값이 비교 기준과 일치하는지 확인한다 */
    setAction(kind) /* 작업을 새 상태로 갱신한다 */
    setActionError(undefined) /* 작업 오류를 새 상태로 갱신한다 */
    dialog.current?.close() /* 대화상자를 submit 처리에 사용한다 */
    try { /* 보고서 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const request = kind === 'repair' ? requestRepair : requestRecheck /* 요청 값을 결정할 조건을 비교한다 */
      const run = await request(selected.id) /* 비동기 작업을 마친 뒤 실행을 받는다 */
      jobs.track([run]) /* 보고서에서 track을 호출한다 */
      onAuditRequested(run.node_id, run.audit_scope) /* 보고서에서 onAuditRequested를 호출한다 */
    } catch (error) { /* 보고서에서 처리 중 발생한 오류를 받아 처리한다 */
      setActionError(error instanceof Error ? error.message : '점검 작업을 요청하지 못했습니다.') /* 작업 오류를 새 상태로 갱신한다 */
    } finally { /* 보고서 성공 여부와 관계없이 마무리한다 */
      setAction(undefined) /* 작업을 새 상태로 갱신한다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  return ( /* 보고서 처리 결과를 호출부에 반환한다 */
    <>{/* 보고서에서 여러 요소를 추가 태그 없이 묶는다 */}
      <ReportSections />{/* 보고서에서 ReportSections을 렌더링한다 */}
      {(jobs.error || loadError || actionError) && <div className="report-read-error" role="alert">{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
        <span>{actionError ?? loadError ?? jobs.error}{report && loadError && ' 마지막으로 확인한 보고서를 표시합니다.'}</span>{/* 작업 오류를 문구에 표시한다 */}
        {(jobs.error || loadError) && <button type="button" className="btn btn-text ops-button" onClick={retryRead}>{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
          <RefreshCw size={15} aria-hidden="true" />다시 조회
        </button>}{/* 1행 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 · 보고서 버튼을 닫는다 */}
      </div>}{/* 보고서 영역을 닫는다 */}
      {selected?.id === selectedId && selected?.snapshot_available === false &&
        <p className="report-read-error" role="status">점검 당시 버전이 없어 조치와 재점검을 할 수 없습니다. 새 점검을 실행하세요.</p>}
      {(selection || loadingRuns) && <div className="card panel report-toolbar report-controls">{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
        <label className="report-select">{/* 보고서 입력 안내를 배치한다 */}
          <span className="report-select-heading"><Server size={16} aria-hidden="true" />점검 서버
            {selection && <small aria-hidden="true">{reports.length}대</small>}{/* 1행 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 · 선택 정보, 보고서 목록을 보고서 본문에 포함한다 */}
          </span>{/* 보고서 문구를 닫는다 */}
          <span className="select-wrap">{/* 보고서 문구를 배치한다 */}
            <select className="form-control" value={nodeId ?? ''} disabled={!selection || Boolean(action)} /* 보고서 선택 목록을 배치한다 */
              onChange={(event) => onSelect(event.target.value)}>{/* 보고서에서 입력값이 바뀔 때 상태를 갱신한다 */}
              {loadingRuns && <option value="">서버 목록 조회 중</option>}{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
              {reports.map((run) => <option value={run.node_id} key={run.node_id}>{run.node_name} · {run.node_id}</option>)}{/* 보고서 목록을 순서대로 화면에 표시한다 */}
            </select>{/* 보고서 선택 목록을 닫는다 */}
            <ChevronDown size={16} aria-hidden="true" />{/* 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          </span>{/* 보고서 문구를 닫는다 */}
        </label>{/* 보고서 입력 안내를 닫는다 */}
        {report ? <div className="report-options">{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
          {auditRow && <button type="button" className="btn btn-outline ops-button" aria-haspopup="dialog"
            onClick={() => setAuditNode(auditRow.assetId)}>auditd · {displayedVerdict(auditRow).label}</button>}
          {report.rows.length > 0 && <ReportDownloadButtons key={report.id} report={report} />}{/* 보고서에서 ReportDownloadButtons을 렌더링한다 */}
          <button className={`btn ${canRepair ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={!canRecheck || Boolean(action)} /* 보고서 작업 버튼을 화면에 배치한다 */
            onClick={() => void submit('recheck')}><RefreshCw size={16} aria-hidden="true" />같은 범위 재점검</button>{/* 보고서에서 클릭할 때 처리할 작업을 연결한다 */}
          {canRepair && <button className="btn btn-solid ops-button" type="button" disabled={Boolean(action)} onClick={() => dialog.current?.showModal()}><Wrench size={16} aria-hidden="true" />auditd 조치 후 재점검</button>}{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
        </div> : !loadError && <div className="report-options report-options-loading" aria-hidden="true"><i /><i /><i /></div>}{/* 보고서 영역을 닫는다 */}
      </div>}{/* 보고서 영역을 닫는다 */}
      {report && latestAttempt?.state === 'failed' && <p className="subtle" role="status">{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
        최근 점검 실패{latestAttempt.error && ' · ' + latestAttempt.error} — 마지막으로 완료한 보고서입니다.
      </p>}{/* 1행 오류를 보고서 본문에 포함한다 · 보고서 문단을 닫는다 */}
      {report && selected?.id !== selectedId && !loadError && <p className="subtle" role="status">새 결과를 불러오는 동안 이전 보고서를 표시합니다.</p>}{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
      {report && selected?.web16_plan_id && selected.id === selectedId && <p className="subtle" role="status">WEB-16 재점검 완료 · 현재 보고서 갱신</p>}{/* 표시 조건에 맞는 보고서 내용만 렌더링한다 */}
      {selected && auditRow && auditNode === auditRow.assetId && <ReportDetail
        row={auditRow} assetName={selected.node_name} fixAction={renderFix(auditRow)} onClose={() => setAuditNode(undefined)} />}
      {report && selected ? (
        report.rows.length ? <AuditReportSheet key={selected.node_id} report={report} highlightWeb16={selected.audit_scope === 'nginx'} /* 표시 조건에 맞는 보고서 내용만 렌더링한다 */
        peers={peers} failedPeers={failedPeers} peersPending={peersPending} /* peers을 하위 컴포넌트에 전달한다 */
        renderFix={renderFix} /> : <p className="subtle" role="status">이 점검에는 KISA 항목이 없습니다.</p>
      ) : !loadError && ( /* LiveReports의 처리 단계를 마친다 */
        selectedId || loadingRuns /* 보고서 조회 결과에 포함할 열을 선택한다 */
          ? <LoadingPanel label={selectedId ? '점검 결과 조회 중' : '보고서 조회 중'} count={13} /> /* 보고서 조건이 참일 때 사용할 값을 정한다 */
          : jobs.runs && <section className="card panel report-no-results" role="status">{/* 보고서 조건이 거짓일 때 사용할 값을 정한다 */}
            <FileText size={22} aria-hidden="true" />{/* 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            <strong>{needsVpc ? '점검할 VPC가 연결되지 않았습니다.' : runs.some(pendingRun) ? '점검을 마치면 보고서가 표시됩니다.' : '아직 완료된 점검이 없습니다.'}</strong>
            {needsVpc && <span className="subtle">인프라를 구성하고 CCE 점검을 마치면 보고서가 표시됩니다.</span>}
            <a className="btn btn-outline ops-button" href={needsVpc ? '#overview' : '#audit'}>{needsVpc ? '운영 현황으로 이동' : 'CCE 점검 보기'}</a>
          </section> /* 보고서 구역을 닫는다 */
      )}{/* LiveReports의 처리 범위를 닫는다 */}
        <dialog ref={dialog} className="report-action-dialog" aria-labelledby="live-repair-title">{/* 보고서 대화상자를 배치한다 */}
          <h2 id="live-repair-title">감사 서비스 조치 및 재점검</h2>{/* ‘감사 서비스 조치 및 재점검’ 구역 제목을 표시한다 */}
          <p><strong>{selected?.node_name}</strong>의 auditd가 없으면 설치합니다. 서비스를 활성화하고 시작한 뒤 재점검합니다.</p>{/* 선택한을 문단에 표시한다 */}
          <form method="dialog" className="button-group">{/* 보고서 입력 양식을 배치한다 */}
            <button className="btn btn-outline ops-button" autoFocus>취소</button>{/* ‘취소’ 버튼을 표시한다 */}
            <button className="btn btn-solid ops-button" type="button" onClick={() => void submit('repair')}>조치 실행</button>{/* ‘조치 실행’ 버튼을 표시한다 */}
          </form>{/* 보고서 입력 양식을 닫는다 */}
        </dialog>{/* 보고서 대화상자를 닫는다 */}
    </> /* 보고서에서 여러 요소를 추가 태그 없이 묶는다 */
  ) /* LiveReports의 인수 구성을 마친다 */
} /* LiveReports의 처리 범위를 닫는다 */
