import { Activity, Cloud, Server } from 'lucide-react'
import type { ReactNode } from 'react'
import { monitoringConnectionStatus, monitoringStatus } from '../../monitoring/monitoringStatus'
import type { MonitoringObservation, NodeStatus } from '../../monitoring/monitoringStatus'
import { ResourceMark } from '../../../components/visuals'
import type { ResourceStatus } from '../../../components/visuals'

export function StackMonitoring({ infrastructure, zones, hasVpc, failed }: {
  infrastructure: ResourceStatus; zones: [string, MonitoringObservation][]; hasVpc: boolean; failed: boolean
}) {
  return <section className="card panel console-stack-observation" aria-label="인프라 및 모니터링 상태">
    <div className="console-observation-state"><Cloud size={16} aria-hidden="true" /><strong>{infrastructure.label}</strong>
      <span aria-hidden="true"><ResourceMark status={infrastructure} /></span></div>
    {hasVpc && (zones.length ? <ul className="console-observation-zones" aria-label="가용 영역별 모니터링">
      {zones.map(([zone, observation]) => <li className="console-observation-state" key={zone}>
        <code title={zone}>AZ {zone.slice(-1).toUpperCase()}</code>
        <ResourceMark status={monitoringConnectionStatus(observation)} />
        <ResourceMark status={monitoringStatus[observation.status]} />
      </li>)}
    </ul> : <span className="console-observation-state"><Activity size={16} aria-hidden="true" />
        {failed ? '모니터링 조회 불가' : '모니터링 상태 확인 대기'}
    </span>)}
  </section>
}

export function InventorySummary({ health, services, observed, loading }: {
  health: NodeStatus[]; services: NodeStatus[]; observed: boolean; loading: boolean
}) {
  const total = health.length
  const awaiting: ResourceStatus | undefined = observed ? undefined : loading
    ? { label: 'AWS 서버 요약 조회 중', tone: 'blue' } : { label: 'AWS 서버 미확인', tone: 'muted' }

  return (
    <section className="summary-strip overview-summary console-live-summary" aria-label="운영 요약" aria-busy={loading}>
      <section className="stat">
        <h2><Server size={16} aria-hidden="true" />AWS 인스턴스</h2>
        <div className="console-summary-reading"><strong>{observed ? `${total}대` : '—'}</strong></div>
      </section>
      <ServiceCheckSummary title="AWS EC2 검사" icon={<Server size={16} aria-hidden="true" />} checks={health} awaiting={awaiting} />
      <ServiceCheckSummary title="서비스 응답" icon={<Activity size={16} aria-hidden="true" />} checks={services} awaiting={awaiting} />
    </section>
  )
}

function ServiceCheckSummary({ title, icon, checks, awaiting }: { title: string; icon: ReactNode; checks: NodeStatus[]; awaiting?: ResourceStatus }) {
  const good = checks.filter(({ tone }) => tone === 'good').length
  const failed = checks.find(({ tone }) => tone === 'bad')
  const status: ResourceStatus = failed ? { ...failed, tone: 'bad' }
    : good && good === checks.length ? { label: '전체 확인', tone: 'good' } : { label: '일부 또는 전체 확인 대기', tone: 'muted' }
  return <section className="stat">
    <h2>{icon}{title}</h2>
    <div className="console-summary-reading"><strong>{awaiting ? '—' : `${good} / ${checks.length}`}</strong><ResourceMark status={awaiting ?? status} /></div>
  </section>
}
