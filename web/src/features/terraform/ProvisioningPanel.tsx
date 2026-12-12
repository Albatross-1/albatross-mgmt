import { ListTree } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { AwsInventory } from '../../observations/awsInventory'
import { emptyProvisioningTimeline, observeProvisioning, provisioningPollInterval } from './provisioningTimeline'
import type { ProvisioningEvent } from './provisioningTimeline'
import type { ServiceObservation } from '../../observations/serviceHealth'
import { formatDateTime, formatTime } from '../../utils/time'
import { ResourceMark, StatusMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'

const resourceLabels: Record<ProvisioningEvent['kind'], string> = {
  vpc: 'VPC', subnet: '서브넷', instance: 'EC2', service: '서비스',
}
const labels: Record<string, { text: string; tone: Tone }> = {
  available: { text: '사용 가능', tone: 'good' },
  pending: { text: '생성·시작 중', tone: 'blue' },
  running: { text: '실행 중', tone: 'blue' },
  healthy: { text: '정상 확인', tone: 'good' },
  unavailable: { text: '사용 불가', tone: 'bad' },
  failed: { text: '생성 실패', tone: 'bad' },
  'failed-insufficient-capacity': { text: '용량 부족', tone: 'bad' },
  stopping: { text: '중지 중', tone: 'muted' },
  stopped: { text: '중지됨', tone: 'muted' },
  'shutting-down': { text: '종료 중', tone: 'muted' },
}

export function ProvisioningPanel({ inventory, services, healthAt }: {
  inventory?: AwsInventory
  services: ReadonlyMap<string, ServiceObservation[]>
  healthAt?: number
}) {
  const [timeline, setTimeline] = useState(emptyProvisioningTimeline)
  useEffect(() => {
    if (inventory) setTimeline((previous) => observeProvisioning(previous, inventory, services, healthAt))
  }, [inventory, services, healthAt])

  return (
    <section className="card panel" aria-labelledby="provisioning-title">
      <header className="panel-heading">
        <h2 id="provisioning-title"><ListTree size={16} aria-hidden="true" />AWS 배포 관측</h2>
        <span className="subtle mono">AWS {provisioningPollInterval / 1000}초 · KST</span>
      </header>
      <div className="provisioning-log" role="log" aria-label="AWS 배포 관측 기록" tabIndex={0}>
        {timeline.events.length ? (
          <ol className="provisioning-list">
            {[...timeline.events].reverse().map((event) => {
              const label = labels[event.state] ?? { text: event.state, tone: 'muted' as const }
              return <li key={event.key}>
                <StatusMark tone={label.tone} />
                <div><strong>{event.name}</strong><small>{resourceLabels[event.kind]}{event.detail && <span> · {event.detail}</span>}</small></div>
                <span className={`badge tag ${label.tone}`}>{label.text}</span>
                <time className="mono" dateTime={new Date(event.at).toISOString()} title={`${formatDateTime(event.at)} KST`}>{formatTime(event.at)}</time>
              </li>
            })}
          </ol>
        ) : <div className="panel-body"><ResourceMark status={{ label: '리소스 관측 대기', tone: 'muted' }} /></div>}
      </div>
    </section>
  )
}
