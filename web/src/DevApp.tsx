import { useEffect, useRef, useState } from 'react' /* 개발 화면에 필요한 React 기능을 불러온다 */
import { AppShell, navigate, useRoute } from './AppShell' /* 개발 화면에 필요한 AppShell 모듈을 불러온다 */
import { Audit } from './features/demo/Audit' /* 개발 화면에 필요한 Audit 모듈을 불러온다 */
import { Overview } from './features/demo/Overview' /* 개발 화면에 필요한 Overview 모듈을 불러온다 */
import { Reports } from './features/demo/Reports' /* 개발 화면에 필요한 Reports 모듈을 불러온다 */
import { COLLECTION_MS, initialReport, JOB_STEPS, makeReport, RESTORE_STEPS, saveDemoReport } from './features/demo/demo' /* 개발 화면에 필요한 demo 모듈을 불러온다 */
import type { Alert, DemoEnvironment, DrillCollection, Job, Report, Revision } from './features/demo/demo' /* demo에서 타입 정보만 가져온다 */
import type { ScanScope } from './features/audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { loadDemoEnvironment } from './features/demo/demoData' /* 개발 화면에 필요한 demoData 모듈을 불러온다 */
import { Incidents } from './features/incidents/Incidents' /* 개발 화면에 필요한 Incidents 모듈을 불러온다 */

export default function DevApp() { /* 개발 화면의 DevApp을 화면에 구성한다 */
  const [environment, setEnvironment] = useState<DemoEnvironment>() /* 실행 환경을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState<string>() /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* 개발 화면 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* 개발 화면 요청을 취소할 제어 객체를 만든다 */
    loadDemoEnvironment(controller.signal) /* 개발 화면에서 loadDemoEnvironment을 호출한다 */
      .then((data) => { if (!controller.signal.aborted) setEnvironment(data) }) /* 개발 화면에서 then을 호출한다 */
      .catch(() => { if (!controller.signal.aborted) setError('데모 환경을 불러오지 못했습니다.') }) /* 개발 화면에서 catch을 호출한다 */
    return () => controller.abort() /* 이전 개발 화면 요청을 중단한다 */
  }, []) /* 개발 화면에서 같은 작업을 매번 다시 만들지 않는다 */

  if (environment) return <DemoConsole data={environment} /> /* 실행 환경 조건에 해당하면 여기서 결과를 반환한다 */
  return <AppShell page="overview" environment="dev"><p className="panel-body subtle" role={error ? 'alert' : 'status'}>{error ?? '데모 환경 조회 중'}</p></AppShell> /* 개발 화면에서 AppShell을 렌더링한다 */
} /* DevApp의 처리 범위를 닫는다 */

function DemoConsole({ data }: { data: DemoEnvironment }) { /* 개발 화면의 DemoConsole를 화면에 구성한다 */
  const { page, incidentReport, incidentId } = useRoute() /* 개발 화면에서 페이지를 관리할 훅을 호출한다 */
  const [targetIds, setTargetIds] = useState<string[]>([data.audit.remediationNodeId]) /* 대상 ID 목록을 화면 상태로 두고 갱신 함수를 받는다 */
  const [scope, setScope] = useState<ScanScope>('auto') /* 범위를 화면 상태로 두고 갱신 함수를 받는다 */
  const [revision, setRevision] = useState<Revision>() /* 리비전을 화면 상태로 두고 갱신 함수를 받는다 */
  const [job, setJob] = useState<Job>() /* 작업을 화면 상태로 두고 갱신 함수를 받는다 */
  const [labFixed, setLabFixed] = useState(false) /* labFixed를 화면 상태로 두고 갱신 함수를 받는다 */
  const [web16Fixed, setWeb16Fixed] = useState(false) /* web16Fixed를 화면 상태로 두고 갱신 함수를 받는다 */
  const [reports, setReports] = useState(() => [initialReport(data)]) /* 보고서 목록을 화면 상태로 두고 갱신 함수를 받는다 */
  const nextReport = useRef(2) /* 렌더링 사이에 다음 보고서를 보관할 참조를 만든다 */
  const [reportId, setReportId] = useState(reports[0].id) /* 보고서 ID를 화면 상태로 두고 갱신 함수를 받는다 */
  const [faultKinds, setFaultKinds] = useState(() => new Map<string, 'service' | 'server'>()) /* faultKinds을 화면 상태로 두고 갱신 함수를 받는다 */
  const [requestedDown, setRequestedDown] = useState(() => new Set<string>()) /* requestedDown을 화면 상태로 두고 갱신 함수를 받는다 */
  const requestedNodes = useRef(requestedDown) /* 렌더링 사이에 요청 노드 목록을 보관할 참조를 만든다 */
  const [collection, setCollection] = useState<DrillCollection>(() => ({ downNodes: requestedDown, alerts: [] })) /* collection을 화면 상태로 두고 갱신 함수를 받는다 */
  const [restoreStep, setRestoreStep] = useState<number | null>(null) /* 복원 단계를 화면 상태로 두고 갱신 함수를 받는다 */
  const primaryDb = data.cloud.databaseRoute.primaryNodeId /* 개발 화면의 Primary DB를 정한다 */

  useEffect(() => { /* 개발 화면 상태와 외부 동작을 동기화한다 */
    const timer = window.setInterval(() => { /* 타이머 값을 결정할 조건을 비교한다 */
      const downNodes = requestedNodes.current /* 개발 화면의 downNodes을 정한다 */
      const at = Date.now() /* 현재 시점을 시각 값으로 기록한다 */
      setCollection((previous) => { /* Collection을 새 상태로 갱신한다 */
        if (previous.downNodes === downNodes) return previous /* previous.downNodes 조건에 해당하면 여기서 결과를 반환한다 */
        const alerts: Alert[] = [] /* alerts 항목을 모을 빈 공간을 준비한다 */
        for (const nodeId of downNodes) { /* 개발 화면에서 노드 ID를 하나씩 처리한다 */
          if (!previous.downNodes.has(nodeId)) alerts.push({ at, nodeId, running: false }) /* previous.downNodes.has 조건이 성립하지 않는 경우를 처리한다 */
        } /* DemoConsole의 처리 범위를 닫는다 */
        for (const nodeId of previous.downNodes) { /* 개발 화면에서 노드 ID를 하나씩 처리한다 */
          if (!downNodes.has(nodeId)) alerts.push({ at, nodeId, running: true }) /* downNodes.has 조건이 성립하지 않는 경우를 처리한다 */
        } /* DemoConsole의 처리 범위를 닫는다 */
        return { downNodes, alerts: [...alerts, ...previous.alerts].slice(0, 5) } /* 개발 화면 처리 결과를 호출부에 반환한다 */
      }) /* DemoConsole의 처리 범위를 닫는다 */
    }, COLLECTION_MS) /* 개발 화면 콜백 실행 시점과 전달 인수를 정한다 */
    return () => window.clearInterval(timer) /* 기존 개발 화면 예약을 취소해 중복 실행을 막는다 */
  }, []) /* 개발 화면에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* 개발 화면 상태와 외부 동작을 동기화한다 */
    if (restoreStep === null || restoreStep >= RESTORE_STEPS.length) return /* 복원 단계 값이 있는지 확인한다 */
    const timer = window.setTimeout(() => setRestoreStep(restoreStep + 1), 1100) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(timer) /* 기존 개발 화면 예약을 취소해 중복 실행을 막는다 */
  }, [restoreStep]) /* 개발 화면에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 개발 화면 상태와 외부 동작을 동기화한다 */
    if (!job || job.reportId) return /* 작업 조건이 성립하지 않는 경우를 처리한다 */

    const timer = window.setTimeout(() => { /* 타이머 타이머로 다음 처리를 예약한다 */
      if (job.stage < JOB_STEPS[job.kind].length - 1) { /* job.stage 조건에 따라 개발 화면 처리를 나눈다 */
        setJob({ ...job, stage: job.stage + 1 }) /* 작업을 새 상태로 갱신한다 */
        return /* 개발 화면 처리를 여기서 끝낸다 */
      } /* DemoConsole의 처리 범위를 닫는다 */

      const fixed = labFixed || job.kind === 'recheck' /* fixed 값을 결정할 조건을 비교한다 */
      const tokensFixed = web16Fixed || job.kind === 'web16' /* tokensFixed 값을 결정할 조건을 비교한다 */
      const report = makeReport(data, job, nextReport.current++, fixed, tokensFixed) /* makeReport 호출 결과를 보고서 값으로 사용한다 */
      setLabFixed(fixed) /* LabFixed를 새 상태로 갱신한다 */
      setWeb16Fixed(tokensFixed) /* Web16Fixed를 새 상태로 갱신한다 */
      setReports((previous) => saveDemoReport(previous, report)) /* 보고서 목록을 새 상태로 갱신한다 */
      setReportId(report.id) /* 보고서 ID를 새 상태로 갱신한다 */
      setJob({ ...job, reportId: report.id }) /* 작업을 새 상태로 갱신한다 */
    }, 700) /* DemoConsole의 처리 단계를 마친다 */

    return () => window.clearTimeout(timer) /* 기존 개발 화면 예약을 취소해 중복 실행을 막는다 */
  }, [data, job, labFixed, web16Fixed]) /* 개발 화면에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const isBusy = Boolean(job && !job.reportId) /* isBusy 값을 결정할 조건을 비교한다 */

  function viewReport(id: string) { /* ID를 받아 개발 화면의 viewReport 작업을 처리한다 */
    setReportId(id) /* 보고서 ID를 새 상태로 갱신한다 */
    navigate('reports') /* 개발 화면에서 navigate를 호출한다 */
  } /* viewReport의 처리 범위를 닫는다 */

  function startScan() { /* 개발 화면에서 scan을 시작한다 */
    if (isBusy || !revision || targetIds.length === 0) return /* isBusy 값이 비교 기준과 일치하는지 확인한다 */
    setJob({ kind: 'scan', targetIds, revision, scope, stage: 0 }) /* 작업을 새 상태로 갱신한다 */
  } /* startScan의 처리 범위를 닫는다 */

  function startRecheck(report: Report) { /* 개발 화면에서 recheck을 시작한다 */
    if (isBusy || labFixed || !report.findings.some((finding) => finding.nodeId === data.audit.remediationNodeId && /* isBusy 값이 비교 기준과 일치하는지 확인한다 */
      finding.code === 'linux.auditd.service' && finding.status === 'fail')) return /* 개발 화면 값과 기대값을 비교한다 */

    setJob({ kind: 'recheck', targetIds: [data.audit.remediationNodeId], revision: report.revision, stage: 0 }) /* 작업을 새 상태로 갱신한다 */
    navigate('audit') /* 개발 화면에서 navigate를 호출한다 */
  } /* startRecheck의 처리 범위를 닫는다 */

  function startWeb16(report: Report, nodeId: string) { /* 개발 화면에서 web16를 시작한다 */
    if (isBusy || web16Fixed || nodeId !== data.audit.web16?.nodeId || !reports.some((item) => item.id === report.id)) return /* isBusy 값이 비교 기준과 일치하는지 확인한다 */
    if (!report.findings.some((row) => row.nodeId === nodeId && row.code === 'WEB-16' && row.status === 'fail')) return /* report.findings.some 값이 비교 기준과 일치하는지 확인한다 */
    setJob({ kind: 'web16', targetIds: [nodeId], revision: report.revision, scope: 'nginx', stage: 0 }) /* 작업을 새 상태로 갱신한다 */
  } /* startWeb16의 처리 범위를 닫는다 */

  function requestNodeToggle(id: string, kind?: 'service' | 'server') { /* ID, 유형을 받아 개발 화면의 requestNodeToggle 작업을 처리한다 */
    if (!data.nodes.find((node) => node.id === id)?.drill || (id === primaryDb && restoreStep !== null)) return /* data.nodes.find 값이 비교 기준과 일치하는지 확인한다 */
    const next = new Set(requestedNodes.current) /* 다음 항목의 중복을 없앤다 */
    if (!next.delete(id)) { /* next.delete 조건이 성립하지 않는 경우를 처리한다 */
      next.add(id) /* 다음에 항목을 추가한다 */
      setFaultKinds((current) => new Map(current).set(id, kind ?? 'service')) /* FaultKinds을 새 상태로 갱신한다 */
    } /* requestNodeToggle의 처리 범위를 닫는다 */
    requestedNodes.current = next /* 개발 화면의 requestedNodes.current을 정한다 */
    setRequestedDown(next) /* RequestedDown을 새 상태로 갱신한다 */
  } /* requestNodeToggle의 처리 범위를 닫는다 */

  function startRestore() { /* 개발 화면에서 복원을 시작한다 */
    if (restoreStep === null && collection.downNodes.has(primaryDb) && requestedNodes.current.has(primaryDb)) setRestoreStep(0) /* 복원 단계 값이 있는지 확인한다 */
  } /* startRestore의 처리 범위를 닫는다 */

  return ( /* 개발 화면 처리 결과를 호출부에 반환한다 */
    <AppShell page={page} environment="dev">{/* 개발 화면에서 AppShell을 렌더링한다 */}
      {page === 'overview' && <Overview /* 표시 조건에 맞는 개발 화면 내용만 렌더링한다 */
        data={data} /* 데이터를 하위 컴포넌트에 전달한다 */
        collection={collection} /* collection을 하위 컴포넌트에 전달한다 */
        requestedDown={requestedDown} /* requestedDown을 하위 컴포넌트에 전달한다 */
        faultKinds={faultKinds} /* faultKinds을 하위 컴포넌트에 전달한다 */
        onToggleNode={requestNodeToggle} /* onToggleNode를 하위 컴포넌트에 전달한다 */
        restoreStep={restoreStep} /* 복원 단계를 하위 컴포넌트에 전달한다 */
        onRestoreDb={startRestore} /* onRestoreDb를 하위 컴포넌트에 전달한다 */
        latestReport={reports[0]} /* 최근 보고서를 하위 컴포넌트에 전달한다 */
        onViewReport={() => viewReport(reports[0].id)} /* onViewReport을 하위 컴포넌트에 전달한다 */
        onPrepareAudit={(id, nextScope = 'auto') => { /* onPrepareAudit을 하위 컴포넌트에 전달한다 */
          if (!isBusy) { /* isBusy 조건이 성립하지 않는 경우를 처리한다 */
            if (id) setTargetIds([id]) /* ID 조건에 따라 개발 화면 처리를 나눈다 */
            setScope(nextScope) /* 범위를 새 상태로 갱신한다 */
          } /* DemoConsole의 처리 범위를 닫는다 */
          navigate('audit') /* 개발 화면에서 navigate를 호출한다 */
        }} /* DemoConsole의 처리 범위를 닫는다 */
      />}{/* DemoConsole의 처리 범위를 닫는다 */}
      {page === 'audit' && <Audit /* 표시 조건에 맞는 개발 화면 내용만 렌더링한다 */
        data={data} /* 데이터를 하위 컴포넌트에 전달한다 */
        revision={revision} /* 리비전을 하위 컴포넌트에 전달한다 */
        onSync={setRevision} /* onSync를 하위 컴포넌트에 전달한다 */
        targetIds={targetIds} /* 대상 ID 목록을 하위 컴포넌트에 전달한다 */
        onTargetsChange={setTargetIds} /* onTargetsChange를 하위 컴포넌트에 전달한다 */
        scope={scope} /* 범위를 하위 컴포넌트에 전달한다 */
        onScopeChange={setScope} /* onScopeChange를 하위 컴포넌트에 전달한다 */
        job={job} /* 작업을 하위 컴포넌트에 전달한다 */
        busy={isBusy} /* 작업 진행 여부를 하위 컴포넌트에 전달한다 */
        onScan={startScan} /* onScan을 하위 컴포넌트에 전달한다 */
        onViewReport={viewReport} /* onViewReport을 하위 컴포넌트에 전달한다 */
      />}{/* DemoConsole의 처리 범위를 닫는다 */}
      {(page === 'incidents' || incidentReport) && <Incidents id={incidentId} report={incidentReport} />}{/* 표시 조건에 맞는 개발 화면 내용만 렌더링한다 */}
      {page === 'reports' && !incidentReport && <Reports /* 표시 조건에 맞는 개발 화면 내용만 렌더링한다 */
        nodes={data.nodes} /* 노드 목록을 하위 컴포넌트에 전달한다 */
        remediationNodeId={data.audit.remediationNodeId} /* remediationNodeId를 하위 컴포넌트에 전달한다 */
        reports={reports} /* 보고서 목록을 하위 컴포넌트에 전달한다 */
        selectedId={reportId} /* 선택한 ID를 하위 컴포넌트에 전달한다 */
        onSelect={setReportId} /* onSelect을 하위 컴포넌트에 전달한다 */
        busy={isBusy} /* 작업 진행 여부를 하위 컴포넌트에 전달한다 */
        labFixed={labFixed} /* labFixed를 하위 컴포넌트에 전달한다 */
        onRecheck={startRecheck} /* onRecheck을 하위 컴포넌트에 전달한다 */
        web16={data.audit.web16} /* web16를 하위 컴포넌트에 전달한다 */
        web16Running={isBusy && job?.kind === 'web16'} /* web16Running을 하위 컴포넌트에 전달한다 */
        onApplyWeb16={startWeb16} /* onApplyWeb16를 하위 컴포넌트에 전달한다 */
        onOpenAudit={() => navigate('audit')} /* onOpenAudit을 하위 컴포넌트에 전달한다 */
      />}{/* DemoConsole의 처리 범위를 닫는다 */}
    </AppShell> /* 개발 화면 AppShell을 닫는다 */
  ) /* DemoConsole의 인수 구성을 마친다 */
} /* DemoConsole의 처리 범위를 닫는다 */
