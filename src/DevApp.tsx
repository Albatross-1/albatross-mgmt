import { useEffect, useRef, useState } from 'react'
import { AppShell, navigate, usePage } from './AppShell'
import { Audit } from './Audit'
import { Costs } from './Costs'
import { Overview } from './Overview'
import { Reports } from './Reports'
import { COLLECTION_MS, initialReport, JOB_STEPS, makeReport, RESTORE_STEPS, saveDemoReport } from './demo'
import type { Alert, DemoEnvironment, DrillCollection, Job, Report, Revision } from './demo'
import { loadDemoEnvironment } from './demoData'

export default function DevApp() {
  const [environment, setEnvironment] = useState<DemoEnvironment>()
  const [error, setError] = useState<string>()

  useEffect(() => {
    const controller = new AbortController()
    loadDemoEnvironment(controller.signal)
      .then((data) => { if (!controller.signal.aborted) setEnvironment(data) })
      .catch(() => { if (!controller.signal.aborted) setError('데모 환경을 불러오지 못했습니다.') })
    return () => controller.abort()
  }, [])

  if (environment) return <DemoConsole data={environment} />
  return <AppShell page="overview" environment="dev"><p className="panel-body subtle" role={error ? 'alert' : 'status'}>{error ?? '데모 환경 조회 중'}</p></AppShell>
}

function DemoConsole({ data }: { data: DemoEnvironment }) {
  const page = usePage()
  const [nodeId, setNodeId] = useState(data.initialNodeId)
  const [targetIds, setTargetIds] = useState<string[]>([data.audit.remediationNodeId])
  const [revision, setRevision] = useState<Revision>()
  const [job, setJob] = useState<Job>()
  const [labFixed, setLabFixed] = useState(false)
  const [reports, setReports] = useState(() => [initialReport(data)])
  const nextReport = useRef(2)
  const [reportId, setReportId] = useState(reports[0].id)
  const [requestedDown, setRequestedDown] = useState(() => new Set<string>())
  const requestedNodes = useRef(requestedDown)
  const [collection, setCollection] = useState<DrillCollection>(() => ({ downNodes: requestedDown, alerts: [] }))
  const [restoreStep, setRestoreStep] = useState<number | null>(null)
  const primaryDb = data.cloud.databaseRoute.primaryNodeId

  useEffect(() => {
    const timer = window.setInterval(() => {
      const downNodes = requestedNodes.current
      const at = Date.now()
      setCollection((previous) => {
        if (previous.downNodes === downNodes) return previous
        const alerts: Alert[] = []
        for (const nodeId of downNodes) {
          if (!previous.downNodes.has(nodeId)) alerts.push({ at, nodeId, running: false })
        }
        for (const nodeId of previous.downNodes) {
          if (!downNodes.has(nodeId)) alerts.push({ at, nodeId, running: true })
        }
        return { downNodes, alerts: [...alerts, ...previous.alerts].slice(0, 5) }
      })
    }, COLLECTION_MS)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (restoreStep === null || restoreStep >= RESTORE_STEPS.length) return
    const timer = window.setTimeout(() => setRestoreStep(restoreStep + 1), 1100)
    return () => window.clearTimeout(timer)
  }, [restoreStep])

  useEffect(() => {
    if (!job || job.reportId) return

    const timer = window.setTimeout(() => {
      if (job.stage < JOB_STEPS[job.kind].length - 1) {
        setJob({ ...job, stage: job.stage + 1 })
        return
      }

      const fixed = labFixed || job.kind === 'recheck'
      const report = makeReport(data, job, nextReport.current++, fixed)
      setLabFixed(fixed)
      setReports((previous) => saveDemoReport(previous, report))
      setReportId(report.id)
      setJob({ ...job, reportId: report.id })
    }, 700)

    return () => window.clearTimeout(timer)
  }, [data, job, labFixed])

  const isBusy = Boolean(job && !job.reportId)

  function viewReport(id: string) {
    setReportId(id)
    navigate('reports')
  }

  function startScan() {
    if (isBusy || !revision || targetIds.length === 0) return
    setJob({ kind: 'scan', targetIds, revision, stage: 0 })
  }

  function startRecheck(report: Report) {
    if (isBusy || labFixed || !report.findings.some((finding) => finding.nodeId === data.audit.remediationNodeId && !finding.passed)) return

    setJob({ kind: 'recheck', targetIds: [data.audit.remediationNodeId], revision: report.revision, stage: 0 })
    navigate('audit')
  }

  function requestNodeToggle(id: string) {
    if (!data.nodes.find((node) => node.id === id)?.drill || (id === primaryDb && restoreStep !== null)) return
    const next = new Set(requestedNodes.current)
    if (!next.delete(id)) next.add(id)
    requestedNodes.current = next
    setRequestedDown(next)
  }

  function startRestore() {
    if (restoreStep === null && collection.downNodes.has(primaryDb) && requestedNodes.current.has(primaryDb)) setRestoreStep(0)
  }

  return (
    <AppShell page={page} environment="dev">
      {page === 'overview' && <Overview
        data={data}
        node={data.nodes.find(({ id }) => id === nodeId) ?? data.nodes[0]}
        onNodeChange={setNodeId}
        collection={collection}
        requestedDown={requestedDown}
        onToggleNode={requestNodeToggle}
        restoreStep={restoreStep}
        onRestoreDb={startRestore}
        latestReport={reports[0]}
        onViewReport={() => viewReport(reports[0].id)}
        onPrepareAudit={(id) => { if (id && !isBusy) setTargetIds([id]); navigate('audit') }}
      />}
      {page === 'audit' && <Audit
        data={data}
        revision={revision}
        onSync={setRevision}
        targetIds={targetIds}
        onTargetsChange={setTargetIds}
        job={job}
        busy={isBusy}
        onScan={startScan}
        onViewReport={viewReport}
      />}
      {page === 'reports' && <Reports
        nodes={data.nodes}
        remediationNodeId={data.audit.remediationNodeId}
        reports={reports}
        selectedId={reportId}
        onSelect={setReportId}
        busy={isBusy}
        labFixed={labFixed}
        onRecheck={startRecheck}
        onOpenAudit={() => navigate('audit')}
      />}
      {page === 'costs' && <Costs costData={data.costs} />}
    </AppShell>
  )
}
