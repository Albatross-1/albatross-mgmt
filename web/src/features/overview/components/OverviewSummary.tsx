import { Activity, Cloud, Server } from 'lucide-react' /* 운영 요약에 쓸 아이콘을 선택한다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { monitoringConnectionStatus, monitoringStatus } from '../../monitoring/monitoringStatus' /* 운영 요약에 필요한 monitoringStatus 모듈을 불러온다 */
import type { MonitoringObservation, NodeStatus } from '../../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */
import { ResourceMark } from '../../../components/visuals' /* 운영 요약에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus } from '../../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

export function StackMonitoring({ infrastructure, zones, hasVpc, failed }: { /* 각 가용 영역에서 연결과 수집 여부를 구분해 표시한다 */
  infrastructure: ResourceStatus; zones: [string, MonitoringObservation][]; hasVpc: boolean; failed: boolean /* infrastructure 항목에 대응하는 값을 지정한다 */
}) { /* StackMonitoring의 처리 단계를 마친다 */
  return <section className="card panel console-stack-observation" aria-label="인프라 및 모니터링 상태">{/* 운영 요약 구역을 배치한다 */}
    <div className="console-observation-state"><Cloud size={16} aria-hidden="true" /><strong>{infrastructure.label}</strong>{/* 운영 요약의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <span aria-hidden="true"><ResourceMark status={infrastructure} /></span></div>{/* 운영 요약의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    {hasVpc && (zones.length ? <ul className="console-observation-zones" aria-label="가용 영역별 모니터링">{/* 표시 조건에 맞는 운영 요약 내용만 렌더링한다 */}
      {zones.map(([zone, observation]) => <li className="console-observation-state" key={zone}>{/* 영역 목록을 순서대로 화면에 표시한다 */}
        <code title={zone}>AZ {zone.slice(-1).toUpperCase()}</code>{/* 운영 요약 코드 표시를 배치한다 */}
        <ResourceMark status={monitoringConnectionStatus(observation)} />{/* 운영 요약에서 ResourceMark을 렌더링한다 */}
        <ResourceMark status={monitoringStatus[observation.status]} />{/* 운영 요약에서 ResourceMark을 렌더링한다 */}
      </li>)}{/* 운영 요약 목록 항목을 닫는다 */}
    </ul> : <span className="console-observation-state"><Activity size={16} aria-hidden="true" />{/* 운영 요약 목록을 닫는다 */}
        {failed ? '모니터링 조회 불가' : '모니터링 상태 확인 대기'}{/* 표시 조건에 맞는 운영 요약 내용만 렌더링한다 */}
    </span>)}{/* 운영 요약 문구를 닫는다 */}
  </section> /* 운영 요약 구역을 닫는다 */
} /* StackMonitoring의 처리 범위를 닫는다 */

export function InventorySummary({ health, services, observed, loading }: { /* 선택한 VPC의 인스턴스 수와 응답을 요약한다 */
  health: NodeStatus[]; services: NodeStatus[]; observed: boolean; loading: boolean /* 상태 검사 항목에 대응하는 값을 지정한다 */
}) { /* InventorySummary의 처리 단계를 마친다 */
  const total = health.length /* 항목 수를 읽어 합계 계산에 쓴다 */
  const awaiting: ResourceStatus | undefined = observed ? undefined : loading /* 조건에 맞춰 awaiting을 선택한다 */
    ? { label: 'AWS 서버 요약 조회 중', tone: 'blue' } : { label: 'AWS 서버 미확인', tone: 'muted' } /* 운영 요약 조건이 참일 때 사용할 값을 정한다 */

  return ( /* 운영 요약 처리 결과를 호출부에 반환한다 */
    <section className="summary-strip overview-summary console-live-summary" aria-label="운영 요약" aria-busy={loading}>{/* 운영 요약 구역을 배치한다 */}
      <section className="stat">{/* 운영 요약 구역을 배치한다 */}
        <h2><Server size={16} aria-hidden="true" />AWS 인스턴스</h2>{/* 운영 요약의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <div className="console-summary-reading"><strong>{observed ? `${total}대` : '—'}</strong></div>{/* 운영 요약 영역을 배치한다 */}
      </section>{/* 운영 요약 구역을 닫는다 */}
      <ServiceCheckSummary title="AWS EC2 검사" icon={<Server size={16} aria-hidden="true" />} checks={health} awaiting={awaiting} />{/* 운영 요약의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <ServiceCheckSummary title="서비스 응답" icon={<Activity size={16} aria-hidden="true" />} checks={services} awaiting={awaiting} />{/* 운영 요약의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    </section> /* 운영 요약 구역을 닫는다 */
  ) /* InventorySummary의 인수 구성을 마친다 */
} /* InventorySummary의 처리 범위를 닫는다 */

function ServiceCheckSummary({ title, icon, checks, awaiting }: { title: string; icon: ReactNode; checks: NodeStatus[]; awaiting?: ResourceStatus }) { /* 응답을 확인한 수와 검사 대상 수를 함께 표시한다 */
  const good = checks.filter(({ tone }) => tone === 'good').length /* good 조건에 맞는 항목만 남긴다 */
  const failed = checks.find(({ tone }) => tone === 'bad') /* 실패 조건을 만족하는 항목을 찾는다 */
  const status: ResourceStatus = failed ? { ...failed, tone: 'bad' } /* 조건에 맞춰 상태를 선택한다 */
    : good && good === checks.length ? { label: '전체 확인', tone: 'good' } : { label: '일부 또는 전체 확인 대기', tone: 'muted' } /* 운영 요약 조건이 거짓일 때 사용할 값을 정한다 */
  return <section className="stat">{/* 운영 요약 구역을 배치한다 */}
    <h2>{icon}{title}</h2>{/* 운영 요약 구역 제목을 배치한다 */}
    <div className="console-summary-reading"><strong>{awaiting ? '—' : `${good} / ${checks.length}`}</strong><ResourceMark status={awaiting ?? status} /></div>{/* 운영 요약 영역을 배치한다 */}
  </section> /* 운영 요약 구역을 닫는다 */
} /* ServiceCheckSummary의 처리 범위를 닫는다 */
