import { ChevronDown, ExternalLink, ShieldCheck } from 'lucide-react' /* 서버 상세에 쓸 아이콘을 선택한다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { albStatus } from '../albTargetStatus' /* 서버 상세에 필요한 albTargetStatus 모듈을 불러온다 */
import { catalogHasChecks, useAuditCatalog } from '../../audit/auditApi' /* 서버 상세에 필요한 auditApi 모듈을 불러온다 */
import type { AuditScope } from '../../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import type { AwsInstance, AwsInventory, AwsSubnet } from '../../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { DatabaseEvidence } from '../databaseEvidence' /* databaseEvidence에서 타입 정보만 가져온다 */
import type { NodeRequestActivity } from '../../../observations/requestActivity' /* requestActivity에서 타입 정보만 가져온다 */
import { isMonitoringWitness } from '../../monitoring/monitoringStatus' /* 서버 상세에 필요한 monitoringStatus 모듈을 불러온다 */
import type { NodeStatuses } from '../../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */
import { NodeStatusList } from '../TopologyNodeCard' /* 서버 상세에 필요한 TopologyNodeCard 모듈을 불러온다 */
import type { RecoveryPhase } from '../../incidents/recoveryStatus' /* recoveryStatus에서 타입 정보만 가져온다 */
import { healthPollInterval } from '../../../observations/serviceHealth' /* 서버 상세에 필요한 serviceHealth 모듈을 불러온다 */
import type { ServiceObservation } from '../../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */
import { formatDateTimeWithSeconds } from '../../../utils/time' /* 서버 상세에 필요한 time 모듈을 불러온다 */
import type { NginxNode } from '../../incidents/nginxRecovery' /* nginxRecovery에서 타입 정보만 가져온다 */
import type { AlbTarget } from '../../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */
import { ResourceMark, WorkloadMark } from '../../../components/visuals' /* 서버 상세에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus, Tone } from '../../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { serviceNames } from '../workloadIdentity' /* 서버 상세에 필요한 workloadIdentity 모듈을 불러온다 */

const serviceStates = { /* 서버 상세의 serviceStates을 정한다 */
  healthy: { label: '정상', tone: 'good' }, /* 정상 응답 값에 표시할 문구를 연결한다 */
  unhealthy: { label: '응답 확인 실패', tone: 'bad' }, /* 비정상 값에 표시할 문구를 연결한다 */
  unknown: { label: '미확인', tone: 'muted' }, /* 미확인 값에 표시할 문구를 연결한다 */
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }> /* 서버 상세의 처리 단계를 마친다 */

const collectorStates = { /* 서버 상세의 collectorStates을 정한다 */
  healthy: { label: '응답 확인', tone: 'good' }, /* 정상 응답 값에 표시할 문구를 연결한다 */
  unhealthy: { label: '연결 실패', tone: 'bad' }, /* 비정상 값에 표시할 문구를 연결한다 */
  unknown: serviceStates.unknown, /* 미확인 항목에 대응하는 값을 지정한다 */
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }> /* 서버 상세의 처리 단계를 마친다 */

function collectorHealthStatus(services: ServiceObservation[]): ResourceStatus { /* 수집기 응답이 하나라도 실패하면 전체를 실패로 표시한다 */
  const checks = services.filter(({ kind }) => kind === 'collector') /* 검사 목록 조건에 맞는 항목만 남긴다 */
  if (checks.some(({ state }) => state === 'unhealthy')) return collectorStates.unhealthy /* checks.some 조건에 해당하면 여기서 결과를 반환한다 */
  return checks.length > 0 && checks.every(({ state }) => state === 'healthy') ? collectorStates.healthy : collectorStates.unknown /* 서버 상세의 조건 충족 여부를 반환한다 */
} /* collectorHealthStatus의 처리 범위를 닫는다 */

function MonitoringServiceMarks({ services }: { services: readonly ServiceObservation[] }) { /* 서버 상세의 MonitoringServiceMarks을 화면에 구성한다 */
  return <ul className="console-monitoring-services">{/* 서버 상세 목록을 배치한다 */}
    {services.map(({ name, state }) => { /* 서비스 목록을 순서대로 화면에 표시한다 */
      const [label] = serviceNames([name]) /* serviceNames 호출 결과를 라벨 값으로 사용한다 */
      return <li key={name}>{/* 서버 상세 목록 항목을 배치한다 */}
        <WorkloadMark names={[label ?? name]} />{/* 서버 상세에서 WorkloadMark을 렌더링한다 */}
        <strong>{label ?? name}</strong>{/* 라벨을 강조 문구에 표시한다 */}
        <ResourceMark status={state === 'healthy' ? { label: '응답 확인', tone: 'good' } : serviceStates[state]} />{/* 서버 상세에서 ResourceMark을 렌더링한다 */}
      </li> /* 서버 상세 목록 항목을 닫는다 */
    })}{/* MonitoringServiceMarks의 처리 범위를 닫는다 */}
  </ul> /* 서버 상세 목록을 닫는다 */
} /* MonitoringServiceMarks의 처리 범위를 닫는다 */

type DatabaseCheck = DatabaseEvidence['checks'][number] /* 서버 상세에서 사용할 DatabaseCheck 타입을 정의한다 */

const databaseCheckStates = { /* 서버 상세의 databaseCheckStates을 정한다 */
  connected: { label: 'DB 조회 성공', tone: 'good' }, /* connected 항목에 대응하는 값을 지정한다 */
  unavailable: { label: 'DB 조회 실패', tone: 'bad' }, /* unavailable 항목에 대응하는 값을 지정한다 */
  unidentified: { label: 'DB 대상 미확인', tone: 'muted' }, /* unidentified 항목에 대응하는 값을 지정한다 */
} satisfies Record<DatabaseCheck['state'], { label: string; tone: Tone }> /* 서버 상세의 처리 단계를 마친다 */

const recoveryNodeStates: Record<RecoveryPhase, { label: string; tone: Tone }> = { /* 서버 상세의 recoveryNodeStates을 정한다 */
  restoring: { label: '복원 중', tone: 'blue' }, /* restoring 값에 표시할 문구를 연결한다 */
  restore_failed: { label: '복원 실패', tone: 'bad' }, /* 복원 실패 값에 표시할 문구를 연결한다 */
  switching_dns: { label: '복원 확인', tone: 'blue' }, /* switching_dns 값에 표시할 문구를 연결한다 */
  dns_active: { label: '앱 연결 대기', tone: 'blue' }, /* DNS 활성 값에 표시할 문구를 연결한다 */
  dns_observed: { label: '앱 연결 대기', tone: 'blue' }, /* DNS 관측 값에 표시할 문구를 연결한다 */
  dns_failed: { label: '전환 확인 필요', tone: 'bad' }, /* DNS 실패 값에 표시할 문구를 연결한다 */
} /* 서버 상세의 처리 범위를 닫는다 */

export function NginxAccessButton({ url }: { url: string }) { /* 검증된 HTTPS 주소를 새 탭에서 열고 화면에는 접속 버튼만 보여 준다 */
  return <button type="button" className="btn btn-solid ops-button console-nginx-connect" /* 서버 상세 작업 버튼을 화면에 배치한다 */
    onClick={() => window.open(url, '_blank', 'noopener,noreferrer')}>접속<ExternalLink size={15} aria-hidden="true" /></button> /* 새 탭에서 열고 관리 화면 참조와 이전 주소 전달을 차단한다 */
} /* NginxAccessButton의 처리 범위를 닫는다 */

export function InstanceDetails({ instance, subnet, statuses, requests, children, workloads, services, targets, nginxUrl, databaseEndpoint, databaseConnected, databaseCheck, recoveryPhase, healthError, nginx, audit, onAudit }: { /* 선택한 인스턴스에 해당하는 관측값과 가능한 작업을 표시한다 */
  instance?: AwsInstance /* 인스턴스 항목에 대응하는 값을 지정한다 */
  subnet?: AwsSubnet /* 서브넷 항목에 대응하는 값을 지정한다 */
  statuses?: NodeStatuses /* statuses 항목에 대응하는 값을 지정한다 */
  requests?: NodeRequestActivity /* 요청 목록 항목에 대응하는 값을 지정한다 */
  children?: ReactNode /* children 항목에 대응하는 값을 지정한다 */
  workloads: readonly string[] /* 워크로드 목록 항목에 대응하는 값을 지정한다 */
  services: ServiceObservation[] /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  targets: AlbTarget[] /* 대상 목록 항목에 대응하는 값을 지정한다 */
  nginxUrl?: string /* Nginx URL 항목에 대응하는 값을 지정한다 */
  databaseEndpoint?: AwsInventory['database_endpoint'] /* 데이터베이스 엔드포인트 항목에 대응하는 값을 지정한다 */
  databaseConnected: boolean /* databaseConnected 항목에 대응하는 값을 지정한다 */
  databaseCheck?: DatabaseCheck /* 데이터베이스 검사 항목에 대응하는 값을 지정한다 */
  recoveryPhase?: RecoveryPhase /* 복구 단계 항목에 대응하는 값을 지정한다 */
  healthError?: string /* 상태 검사 오류 항목에 대응하는 값을 지정한다 */
  nginx?: NginxNode /* Nginx 항목에 대응하는 값을 지정한다 */
  audit: ReturnType<typeof useAuditCatalog> /* 점검 항목에 대응하는 값을 지정한다 */
  onAudit: (id: string, scope?: AuditScope) => void /* onAudit 호출에 필요한 인수를 정한다 */
}) { /* InstanceDetails의 처리 단계를 마친다 */
  const witness = instance && isMonitoringWitness(instance) /* witness 값을 결정할 조건을 비교한다 */
  const monitoringNode = instance?.role === 'monitoring' /* 모니터링 노드 값을 결정할 조건을 비교한다 */
  const monitoringChecks = monitoringNode ? services.filter(({ kind }) => kind === 'service') : [] /* 모니터링 검사 목록 조건에 맞는 항목만 남긴다 */
  const checks = instance?.aws_status_checks /* 서버 상세의 검사 목록을 정한다 */
  const enrolled = audit.catalog?.targets.some(({ id }) => id === instance?.id) ?? false /* enrolled 조건을 만족하는 항목을 찾는다 */
  let auditHint: string | undefined /* let을 InstanceDetails 처리에 사용한다 */
  if (audit.error) auditHint = '점검 설정 확인 필요' /* audit.error 조건에 따라 서버 상세 처리를 나눈다 */
  else if (!audit.catalog) auditHint = '점검 대상 조회 중' /* audit.catalog 조건이 성립하지 않는 경우를 처리한다 */
  else if (!enrolled) auditHint = '점검 대상 등록 대기' /* enrolled 조건이 성립하지 않는 경우를 처리한다 */
  else if (!audit.catalog.ready) auditHint = audit.catalog.repositories?.some(({ source }) => source) /* audit.catalog.ready 조건이 성립하지 않는 경우를 처리한다 */
    ? '실행할 점검 항목이 없습니다.' : 'Git 스크립트 동기화 필요' /* 서버 상세 조건이 참일 때 사용할 값을 정한다 */
  const nginxScope = enrolled && workloads.includes('NGINX') ? audit.catalog?.scopes?.find(({ id }) => id === 'nginx') : undefined /* Nginx 범위 조건을 만족하는 항목을 찾는다 */
  const facts = instance ? [ /* 조건에 맞춰 확인 정보를 선택한다 */
    ...(checks?.status === 'observed' ? [ /* 서버 상세에서 를 호출한다 */
      { label: 'AWS 시스템 검사', value: checks.system }, /* ‘시스템 검사’ 문구를 서버 상세에 포함한다 */
      { label: 'AWS 인스턴스 검사', value: checks.instance }, /* ‘인스턴스 검사’ 문구를 서버 상세에 포함한다 */
    ] : []), /* InstanceDetails 처리에 필요한 값을 이어서 지정한다 */
    ...(targets.length > 0 ? [{ label: 'ALB 대상 상태', value: targets.map((target) => albStatus(target).label).join(' · ') }] : []), /* 서버 상세에서 를 호출한다 */
    ...(databaseCheck ? [{ label: 'DB 연결', value: databaseCheckStates[databaseCheck.state].label }] : []), /* 서버 상세에서 를 호출한다 */
    ...(recoveryPhase ? [{ label: 'DB 복구', value: recoveryNodeStates[recoveryPhase].label }] : []), /* 서버 상세에서 를 호출한다 */
    ...(databaseConnected ? [{ label: 'PostgreSQL', value: '앱 연결 확인' }] : []), /* 서버 상세에서 를 호출한다 */
    ...(databaseEndpoint && workloads.includes('PostgreSQL') ? [{ label: '사설 DB 접속 주소', value: `${databaseEndpoint.hostname}:${databaseEndpoint.port}` }] : []), /* 서버 상세에서 를 호출한다 */
    { label: '인스턴스 ID', value: instance.id }, /* ‘인스턴스’ 문구를 서버 상세에 포함한다 */
    { label: '가용 영역', value: instance.availability_zone }, /* ‘가용 영역’ 문구를 서버 상세에 포함한다 */
    { label: '서브넷', value: subnet?.name ?? instance.subnet_id }, /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
    ...(subnet?.name ? [{ label: '서브넷 ID', value: instance.subnet_id }] : []), /* 서버 상세에서 를 호출한다 */
    { label: 'CIDR', value: subnet?.cidrs.join(' · ') }, /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
    { label: '유형', value: instance.instance_type }, /* ‘유형’ 문구를 서버 상세에 포함한다 */
    { label: '프라이빗 IP', value: instance.private_ip }, /* ‘프라이빗’ 문구를 서버 상세에 포함한다 */
  ] : [] /* InstanceDetails 처리에 필요한 값을 이어서 지정한다 */

  return ( /* 서버 상세 처리 결과를 호출부에 반환한다 */
    <div className="console-inspector-body">{/* 서버 상세 영역을 배치한다 */}
      {instance && <div className="console-selected-service">{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
        <WorkloadMark names={workloads} /><div><h3>{workloads.join(' · ') || 'EC2'}</h3><p>{instance.name ?? instance.id}</p></div>{/* 서버 상세에서 WorkloadMark을 렌더링한다 */}
        {workloads.length > 0 && <span className="flow-compute-label">EC2</span>}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
        {nginxUrl && <NginxAccessButton url={nginxUrl} />}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
      </div>}{/* 서버 상세 영역을 닫는다 */}
      {instance ? ( /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
        <div className="live-instance-details console-live-detail">{/* 서버 상세 영역을 배치한다 */}
          {statuses && <NodeStatusList detail compute="EC2" statuses={statuses} requests={requests} />}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
          {children}{/* children을 화면에 표시한다 */}
          {!witness && <>{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
          {monitoringNode ? <section className="live-services" aria-labelledby="monitoring-service-checks-title">{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
            <header><h3 id="monitoring-service-checks-title">모니터링 서비스</h3></header>{/* ‘모니터링 서비스’ 머리글을 표시한다 */}
            {monitoringChecks.length > 0 ? <MonitoringServiceMarks services={monitoringChecks} /> /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
              : <p className="live-empty">{healthError ?? '확인된 응답이 없습니다.'}</p>}{/* 서버 상세 조건이 거짓일 때 사용할 값을 정한다 */}
          </section> : <dl className="console-detail-checks">{/* 서버 상세 구역을 닫는다 */}
            <div><dt>지표 수집기</dt><dd><ResourceMark status={collectorHealthStatus(services)} /></dd></div>{/* ‘지표 수집기’ 영역을 표시한다 */}
          </dl>}{/* 서버 상세 설명 목록을 닫는다 */}
          <div className="instance-audit-actions">{/* 서버 상세 영역을 배치한다 */}
            <button className="btn btn-outline ops-button" type="button" disabled={!enrolled} /* 서버 상세 작업 버튼을 화면에 배치한다 */
              aria-describedby={auditHint ? 'instance-audit-hint' : undefined} onClick={() => onAudit(instance.id)}><ShieldCheck size={16} aria-hidden="true" />이 서버 점검</button>{/* 서버 상세에서 접근성 상태를 보조 기기에 전달한다 */}
            {nginxScope && <button className="btn btn-outline ops-button" type="button" disabled={!catalogHasChecks(audit.catalog, nginxScope.id)} /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
              onClick={() => onAudit(instance.id, nginxScope.id)}>Nginx 점검</button>}{/* 서버 상세에서 클릭할 때 처리할 작업을 연결한다 */}
            {auditHint && <small id="instance-audit-hint" className="subtle" role="status" title={audit.error}>{auditHint}</small>}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
          </div></>}{/* 서버 상세 영역을 닫는다 */}
          <details className="detail-disclosure">{/* 서버 상세 상세 영역을 배치한다 */}
            <summary>{witness ? 'EC2·네트워크 정보' : '서비스·네트워크 정보'} <ChevronDown size={16} aria-hidden="true" /></summary>{/* 서버 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            {instance.name === null && <p className="subtle">Name 태그 없음</p>}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
            {!witness && !monitoringNode && <section className="live-services" aria-labelledby="service-checks-title">{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
              <header>{/* 서버 상세 머리글을 배치한다 */}
                <h3 id="service-checks-title">헬스체크 대상</h3>{/* ‘헬스체크 대상’ 항목 제목을 표시한다 */}
                <span className="subtle">{healthPollInterval / 1000}초마다 조회</span>{/* healthPollInterval을 문구에 표시한다 */}
              </header>{/* 서버 상세 머리글을 닫는다 */}
              {services.length > 0 && ( /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
                <ul>{services.map((service) => { /* 서버 상세 목록을 배치한다 */
                  const collector = service.kind === 'collector' /* 수집기 값을 결정할 조건을 비교한다 */
                  const check = (collector ? collectorStates : serviceStates)[service.state] /* 조건에 맞춰 검사를 선택한다 */
                  const scope = enrolled && !collector && service.state === 'healthy' /* 범위 값을 결정할 조건을 비교한다 */
                    && audit.catalog?.scopes?.find(({ service: name }) => name === service.name) /* audit.catalog 조건도 함께 만족해야 한다 */
                  return <li key={`${service.kind}:${service.name}`}>{/* 서버 상세 목록 항목을 배치한다 */}
                    <span>{collector && '수집기 · '}{service.name}</span>{/* 수집기를 문구에 표시한다 */}
                    <span className="live-service-actions">{/* 서버 상세 문구를 배치한다 */}
                      <ResourceMark status={check} />{/* 서버 상세에서 ResourceMark을 렌더링한다 */}
                      {scope && scope.id !== nginxScope?.id && <button className="btn btn-text ops-button live-service-audit" type="button" /* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */
                        disabled={!catalogHasChecks(audit.catalog, scope.id)} /* 서버 상세에서 조작을 막을 조건을 지정한다 */
                        title={`${service.name} 점검`} aria-label={`${service.name} 점검`} onClick={() => onAudit(instance.id, scope.id)}>{/* 제목을 하위 컴포넌트에 전달한다 */}
                        <ShieldCheck size={16} aria-hidden="true" />{/* 서버 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                      </button>}{/* 서버 상세 버튼을 닫는다 */}
                    </span>{/* 서버 상세 문구를 닫는다 */}
                  </li> /* 서버 상세 목록 항목을 닫는다 */
                })}</ul> /* InstanceDetails의 처리 단계를 마친다 */
              )}{/* InstanceDetails의 처리 범위를 닫는다 */}
              {nginx && <dl className="console-detail-checks">{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
                <div><dt>Linux 자동 재시작 (systemd)</dt><dd>{nginx.restarts}회</dd></div>{/* 서버 상세 영역을 배치한다 */}
                <div><dt>Linux 재시작 관측 시각</dt><dd>{nginx.last_restart_at /* 서버 상세 영역을 배치한다 */
                  ? <time dateTime={nginx.last_restart_at}>{formatDateTimeWithSeconds(Date.parse(nginx.last_restart_at))}</time> /* 서버 상세 조건이 참일 때 사용할 값을 정한다 */
                  : '관측 기록 없음'}</dd></div>{/* 서버 상세 조건이 거짓일 때 사용할 값을 정한다 */}
                <div><dt>Nginx 표본 시각</dt><dd><time dateTime={nginx.observed_at}>{formatDateTimeWithSeconds(Date.parse(nginx.observed_at))}</time></dd></div>{/* 서버 상세 영역을 배치한다 */}
              </dl>}{/* 서버 상세 설명 목록을 닫는다 */}
              {instance.role === 'web' && !nginx && <p className="subtle">Nginx 재시작 정보 없음</p>}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
              {!services.some(({ kind }) => kind !== 'collector') && <p className="live-empty">{healthError ?? '수집된 서비스 상태 없음'}</p>}{/* 표시 조건에 맞는 서버 상세 내용만 렌더링한다 */}
            </section>}{/* 서버 상세 구역을 닫는다 */}
            <dl>{facts.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd className="mono">{value || '—'}</dd></div>)}</dl>{/* 서버 상세 설명 목록을 배치한다 */}
          </details>{/* 서버 상세 상세 영역을 닫는다 */}
        </div> /* 서버 상세 영역을 닫는다 */
      ) : <p className="subtle">조회된 인스턴스가 없습니다.</p>}{/* ‘조회된 인스턴스가 없습니다’ 문구를 서버 상세에 포함한다 */}
    </div> /* 서버 상세 영역을 닫는다 */
  ) /* InstanceDetails의 인수 구성을 마친다 */
} /* InstanceDetails의 처리 범위를 닫는다 */
