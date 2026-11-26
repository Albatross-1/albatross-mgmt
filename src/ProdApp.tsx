import { Plug } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import { AppShell, navigate, usePage } from './AppShell'
import type { AuditScope } from './auditApi'
import { LiveAudit } from './LiveAudit'
import { LiveOverview } from './LiveOverview'

const LiveReports = lazy(() => import('./LiveReports').then(({ LiveReports }) => ({ default: LiveReports })))

export default function ProdApp() {
  const page = usePage()
  const [auditSelection, setAuditSelection] = useState<{ nodeId: string; scope: AuditScope }>()
  const [reportNodeId, setReportNodeId] = useState<string>()

  function openAudit(nodeId: string, scope: AuditScope = 'auto') {
    setAuditSelection({ nodeId, scope })
    navigate('audit')
  }

  function openReport(nodeId: string) {
    setReportNodeId(nodeId)
    navigate('reports')
  }

  return (
    <AppShell page={page} environment="prod">
      <div hidden={page !== 'overview'}>
        <LiveOverview active={page === 'overview'} onAudit={openAudit} />
      </div>
      {page === 'audit' && <LiveAudit nodeId={auditSelection?.nodeId} initialScope={auditSelection?.scope} onReport={openReport} />}
      {page === 'reports' && (
        <Suspense fallback={<p className="panel-body subtle" role="status">보고서 화면 준비 중</p>}>
          <LiveReports preferredNodeId={reportNodeId} onSelect={setReportNodeId} onAuditRequested={openAudit} />
        </Suspense>
      )}
      {page === 'costs' && (
        <div className="page">
          <header className="page-heading"><h1 tabIndex={-1}>AWS 비용</h1></header>
          <section className="card panel live-waiting"><div className="waiting-icon"><Plug size={28} aria-hidden="true" /></div><p className="subtle">운영 비용 데이터 소스 연결 대기 중입니다.</p></section>
        </div>
      )}
    </AppShell>
  )
}
