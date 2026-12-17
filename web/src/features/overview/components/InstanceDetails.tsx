import { ChevronDown, ExternalLink, ShieldCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { albStatus } from '../albTargetStatus'
import { catalogHasChecks, useAuditCatalog } from '../../audit/auditApi'
import type { AuditScope } from '../../audit/auditApi'
import type { AwsInstance, AwsInventory, AwsSubnet } from '../../../observations/awsInventory'
import type { DatabaseEvidence } from '../databaseEvidence'
import type { NodeRequestActivity } from '../../../observations/requestActivity'
import { isMonitoringWitness } from '../../monitoring/monitoringStatus'
import type { NodeStatuses } from '../../monitoring/monitoringStatus'
import { NodeStatusList } from '../TopologyNodeCard'
import type { RecoveryPhase } from '../../incidents/recoveryStatus'
import { healthPollInterval } from '../../../observations/serviceHealth'
import type { ServiceObservation } from '../../../observations/serviceHealth'
import { formatDateTimeWithSeconds } from '../../../utils/time'
import type { NginxNode } from '../../incidents/nginxRecovery'
import type { AlbTarget } from '../../../observations/trafficData'
import { ResourceMark, WorkloadMark } from '../../../components/visuals'
import type { ResourceStatus, Tone } from '../../../components/visuals'
import { serviceNames } from '../workloadIdentity'

const serviceStates = {
  healthy: { label: '정상', tone: 'good' },
  unhealthy: { label: '응답 확인 실패', tone: 'bad' },
  unknown: { label: '미확인', tone: 'muted' },
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }>

const collectorStates = {
  healthy: { label: '응답 확인', tone: 'good' },
  unhealthy: { label: '연결 실패', tone: 'bad' },
  unknown: serviceStates.unknown,
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }>

function collectorHealthStatus(services: ServiceObservation[]): ResourceStatus {
  const checks = services.filter(({ kind }) => kind === 'collector')
  if (checks.some(({ state }) => state === 'unhealthy')) return collectorStates.unhealthy
  return checks.length > 0 && checks.every(({ state }) => state === 'healthy') ? collectorStates.healthy : collectorStates.unknown
}

function MonitoringServiceMarks({ services }: { services: readonly ServiceObservation[] }) {
  return <ul className="console-monitoring-services">
    {services.map(({ name, state }) => {
      const [label] = serviceNames([name])
      return <li key={name}>
        <WorkloadMark names={[label ?? name]} />
        <strong>{label ?? name}</strong>
        <ResourceMark status={state === 'healthy' ? { label: '응답 확인', tone: 'good' } : serviceStates[state]} />
      </li>
    })}
  </ul>
}

type DatabaseCheck = DatabaseEvidence['checks'][number]

const databaseCheckStates = {
  connected: { label: 'DB 조회 성공', tone: 'good' },
  unavailable: { label: 'DB 조회 실패', tone: 'bad' },
  unidentified: { label: 'DB 대상 미확인', tone: 'muted' },
} satisfies Record<DatabaseCheck['state'], { label: string; tone: Tone }>

const recoveryNodeStates: Record<RecoveryPhase, { label: string; tone: Tone }> = {
  restoring: { label: '복원 중', tone: 'blue' },
  restore_failed: { label: '복원 실패', tone: 'bad' },
  switching_dns: { label: '복원 확인', tone: 'blue' },
  dns_active: { label: '앱 연결 대기', tone: 'blue' },
  dns_observed: { label: '앱 연결 대기', tone: 'blue' },
  dns_failed: { label: '전환 확인 필요', tone: 'bad' },
}

export function NginxAccessButton({ url }: { url: string }) {
  return <button type="button" className="btn btn-solid ops-button console-nginx-connect"
    onClick={() => window.open(url, '_blank', 'noopener,noreferrer')}>접속<ExternalLink size={15} aria-hidden="true" /></button>
}

export function InstanceDetails({ instance, subnet, statuses, requests, children, workloads, services, targets, nginxUrl, databaseEndpoint, databaseConnected, databaseCheck, recoveryPhase, healthError, nginx, audit, onAudit }: {
  instance?: AwsInstance
  subnet?: AwsSubnet
  statuses?: NodeStatuses
  requests?: NodeRequestActivity
  children?: ReactNode
  workloads: readonly string[]
  services: ServiceObservation[]
  targets: AlbTarget[]
  nginxUrl?: string
  databaseEndpoint?: AwsInventory['database_endpoint']
  databaseConnected: boolean
  databaseCheck?: DatabaseCheck
  recoveryPhase?: RecoveryPhase
  healthError?: string
  nginx?: NginxNode
  audit: ReturnType<typeof useAuditCatalog>
  onAudit: (id: string, scope?: AuditScope) => void
}) {
  const witness = instance && isMonitoringWitness(instance)
  const monitoringNode = instance?.role === 'monitoring'
  const monitoringChecks = monitoringNode ? services.filter(({ kind }) => kind === 'service') : []
  const checks = instance?.aws_status_checks
  const enrolled = audit.catalog?.targets.some(({ id }) => id === instance?.id) ?? false
  let auditHint: string | undefined
  if (audit.error) auditHint = '점검 설정 확인 필요'
  else if (!audit.catalog) auditHint = '점검 대상 조회 중'
  else if (!enrolled) auditHint = '점검 대상 등록 대기'
  else if (!audit.catalog.ready) auditHint = audit.catalog.repositories?.some(({ source }) => source)
    ? '실행할 점검 항목이 없습니다.' : 'Git 스크립트 동기화 필요'
  const nginxScope = enrolled && workloads.includes('NGINX') ? audit.catalog?.scopes?.find(({ id }) => id === 'nginx') : undefined
  const facts = instance ? [
    ...(checks?.status === 'observed' ? [
      { label: 'AWS 시스템 검사', value: checks.system },
      { label: 'AWS 인스턴스 검사', value: checks.instance },
    ] : []),
    ...(targets.length > 0 ? [{ label: 'ALB 대상 상태', value: targets.map((target) => albStatus(target).label).join(' · ') }] : []),
    ...(databaseCheck ? [{ label: 'DB 연결', value: databaseCheckStates[databaseCheck.state].label }] : []),
    ...(recoveryPhase ? [{ label: 'DB 복구', value: recoveryNodeStates[recoveryPhase].label }] : []),
    ...(databaseConnected ? [{ label: 'PostgreSQL', value: '앱 연결 확인' }] : []),
    ...(databaseEndpoint && workloads.includes('PostgreSQL') ? [{ label: '사설 DB 접속 주소', value: `${databaseEndpoint.hostname}:${databaseEndpoint.port}` }] : []),
    { label: '인스턴스 ID', value: instance.id },
    { label: '가용 영역', value: instance.availability_zone },
    { label: '서브넷', value: subnet?.name ?? instance.subnet_id },
    ...(subnet?.name ? [{ label: '서브넷 ID', value: instance.subnet_id }] : []),
    { label: 'CIDR', value: subnet?.cidrs.join(' · ') },
    { label: '유형', value: instance.instance_type },
    { label: '프라이빗 IP', value: instance.private_ip },
  ] : []

  return (
    <div className="console-inspector-body">
      {instance && <div className="console-selected-service">
        <WorkloadMark names={workloads} /><div><h3>{workloads.join(' · ') || 'EC2'}</h3><p>{instance.name ?? instance.id}</p></div>
        {workloads.length > 0 && <span className="flow-compute-label">EC2</span>}
        {nginxUrl && <NginxAccessButton url={nginxUrl} />}
      </div>}
      {instance ? (
        <div className="live-instance-details console-live-detail">
          {statuses && <NodeStatusList detail compute="EC2" statuses={statuses} requests={requests} />}
          {children}
          {!witness && <>
          {monitoringNode ? <section className="live-services" aria-labelledby="monitoring-service-checks-title">
            <header><h3 id="monitoring-service-checks-title">모니터링 서비스</h3></header>
            {monitoringChecks.length > 0 ? <MonitoringServiceMarks services={monitoringChecks} />
              : <p className="live-empty">{healthError ?? '확인된 응답이 없습니다.'}</p>}
          </section> : <dl className="console-detail-checks">
            <div><dt>지표 수집기</dt><dd><ResourceMark status={collectorHealthStatus(services)} /></dd></div>
          </dl>}
          <div className="instance-audit-actions">
            <button className="btn btn-outline ops-button" type="button" disabled={!enrolled}
              aria-describedby={auditHint ? 'instance-audit-hint' : undefined} onClick={() => onAudit(instance.id)}><ShieldCheck size={16} aria-hidden="true" />이 서버 점검</button>
            {nginxScope && <button className="btn btn-outline ops-button" type="button" disabled={!catalogHasChecks(audit.catalog, nginxScope.id)}
              onClick={() => onAudit(instance.id, nginxScope.id)}>Nginx 점검</button>}
            {auditHint && <small id="instance-audit-hint" className="subtle" role="status" title={audit.error}>{auditHint}</small>}
          </div></>}
          <details className="detail-disclosure">
            <summary>{witness ? 'EC2·네트워크 정보' : '서비스·네트워크 정보'} <ChevronDown size={16} aria-hidden="true" /></summary>
            {instance.name === null && <p className="subtle">Name 태그 없음</p>}
            {!witness && !monitoringNode && <section className="live-services" aria-labelledby="service-checks-title">
              <header>
                <h3 id="service-checks-title">헬스체크 대상</h3>
                <span className="subtle">{healthPollInterval / 1000}초마다 조회</span>
              </header>
              {services.length > 0 && (
                <ul>{services.map((service) => {
                  const collector = service.kind === 'collector'
                  const check = (collector ? collectorStates : serviceStates)[service.state]
                  const scope = enrolled && !collector && service.state === 'healthy'
                    && audit.catalog?.scopes?.find(({ service: name }) => name === service.name)
                  return <li key={`${service.kind}:${service.name}`}>
                    <span>{collector && '수집기 · '}{service.name}</span>
                    <span className="live-service-actions">
                      <ResourceMark status={check} />
                      {scope && scope.id !== nginxScope?.id && <button className="btn btn-text ops-button live-service-audit" type="button"
                        disabled={!catalogHasChecks(audit.catalog, scope.id)}
                        title={`${service.name} 점검`} aria-label={`${service.name} 점검`} onClick={() => onAudit(instance.id, scope.id)}>
                        <ShieldCheck size={16} aria-hidden="true" />
                      </button>}
                    </span>
                  </li>
                })}</ul>
              )}
              {nginx && <dl className="console-detail-checks">
                <div><dt>Linux 자동 재시작 (systemd)</dt><dd>{nginx.restarts}회</dd></div>
                <div><dt>Linux 재시작 관측 시각</dt><dd>{nginx.last_restart_at
                  ? <time dateTime={nginx.last_restart_at}>{formatDateTimeWithSeconds(Date.parse(nginx.last_restart_at))}</time>
                  : '관측 기록 없음'}</dd></div>
                <div><dt>Nginx 표본 시각</dt><dd><time dateTime={nginx.observed_at}>{formatDateTimeWithSeconds(Date.parse(nginx.observed_at))}</time></dd></div>
              </dl>}
              {instance.role === 'web' && !nginx && <p className="subtle">Nginx 재시작 정보 없음</p>}
              {!services.some(({ kind }) => kind !== 'collector') && <p className="live-empty">{healthError ?? '수집된 서비스 상태 없음'}</p>}
            </section>}
            <dl>{facts.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd className="mono">{value || '—'}</dd></div>)}</dl>
          </details>
        </div>
      ) : <p className="subtle">조회된 인스턴스가 없습니다.</p>}
    </div>
  )
}
