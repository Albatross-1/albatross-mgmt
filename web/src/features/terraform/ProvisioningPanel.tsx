import { ListTree } from 'lucide-react' /* 인프라 구성에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* 인프라 구성에 필요한 React 기능을 불러온다 */
import type { AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import { emptyProvisioningTimeline, observeProvisioning, provisioningPollInterval } from './provisioningTimeline' /* 인프라 구성에 필요한 provisioningTimeline 모듈을 불러온다 */
import type { ProvisioningEvent } from './provisioningTimeline' /* provisioningTimeline에서 타입 정보만 가져온다 */
import type { ServiceObservation } from '../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */
import { formatDateTime, formatTime } from '../../utils/time' /* 인프라 구성에 필요한 time 모듈을 불러온다 */
import { ResourceMark, StatusMark } from '../../components/visuals' /* 인프라 구성에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

const resourceLabels: Record<ProvisioningEvent['kind'], string> = { /* 인프라 구성의 리소스 라벨 목록을 정한다 */
  vpc: 'VPC', subnet: '서브넷', instance: 'EC2', service: '서비스', /* VPC 값에 표시할 문구를 연결한다 */
} /* 인프라 구성의 처리 범위를 닫는다 */
const labels: Record<string, { text: string; tone: Tone }> = { /* 인프라 구성의 라벨 목록을 정한다 */
  available: { text: '사용 가능', tone: 'good' }, /* 가용 값에 표시할 문구를 연결한다 */
  pending: { text: '생성·시작 중', tone: 'blue' }, /* 대기 중인 값에 표시할 문구를 연결한다 */
  running: { text: '실행 중', tone: 'blue' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  healthy: { text: '정상 확인', tone: 'good' }, /* 정상 응답 값에 표시할 문구를 연결한다 */
  unavailable: { text: '사용 불가', tone: 'bad' }, /* unavailable 값에 표시할 문구를 연결한다 */
  failed: { text: '생성 실패', tone: 'bad' }, /* 실패 값에 표시할 문구를 연결한다 */
  'failed-insufficient-capacity': { text: '용량 부족', tone: 'bad' }, /* failed-insufficient-capacity 값에 표시할 문구를 연결한다 */
  stopping: { text: '중지 중', tone: 'muted' }, /* stopping 값에 표시할 문구를 연결한다 */
  stopped: { text: '중지됨', tone: 'muted' }, /* stopped 값에 표시할 문구를 연결한다 */
  'shutting-down': { text: '종료 중', tone: 'muted' }, /* shutting-down 값에 표시할 문구를 연결한다 */
} /* 인프라 구성의 처리 범위를 닫는다 */

export function ProvisioningPanel({ inventory, services, healthAt }: { /* 인프라 구성의 ProvisioningPanel을 화면에 구성한다 */
  inventory?: AwsInventory /* 인벤토리 항목에 대응하는 값을 지정한다 */
  services: ReadonlyMap<string, ServiceObservation[]> /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  healthAt?: number /* 상태 검사 시각 항목에 대응하는 값을 지정한다 */
}) { /* ProvisioningPanel의 처리 단계를 마친다 */
  const [timeline, setTimeline] = useState(emptyProvisioningTimeline) /* 타임라인을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 인프라 구성 상태와 외부 동작을 동기화한다 */
    if (inventory) setTimeline((previous) => observeProvisioning(previous, inventory, services, healthAt)) /* 인벤토리 조건에 따라 인프라 구성 처리를 나눈다 */
  }, [inventory, services, healthAt]) /* 인프라 구성에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return ( /* 인프라 구성 처리 결과를 호출부에 반환한다 */
    <section className="card panel" aria-labelledby="provisioning-title">{/* 인프라 구성 구역을 배치한다 */}
      <header className="panel-heading">{/* 인프라 구성 머리글을 배치한다 */}
        <h2 id="provisioning-title"><ListTree size={16} aria-hidden="true" />AWS 배포 관측</h2>{/* 인프라 구성의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <span className="subtle mono">AWS {provisioningPollInterval / 1000}초 · KST</span>{/* 인프라 구성 문구를 배치한다 */}
      </header>{/* 인프라 구성 머리글을 닫는다 */}
      <div className="provisioning-log" role="log" aria-label="AWS 배포 관측 기록" tabIndex={0}>{/* 인프라 구성 영역을 배치한다 */}
        {timeline.events.length ? ( /* 표시 조건에 맞는 인프라 구성 내용만 렌더링한다 */
          <ol className="provisioning-list">{/* 인프라 구성 순서 목록을 배치한다 */}
            {[...timeline.events].reverse().map((event) => { /* 인프라 구성에서 사용할 콜백의 입력과 동작을 지정한다 */
              const label = labels[event.state] ?? { text: event.state, tone: 'muted' as const } /* 인프라 구성의 라벨을 정한다 */
              return <li key={event.key}>{/* 인프라 구성 목록 항목을 배치한다 */}
                <StatusMark tone={label.tone} />{/* 인프라 구성에서 StatusMark을 렌더링한다 */}
                <div><strong>{event.name}</strong><small>{resourceLabels[event.kind]}{event.detail && <span> · {event.detail}</span>}</small></div>{/* 인프라 구성 영역을 배치한다 */}
                <span className={`badge tag ${label.tone}`}>{label.text}</span>{/* label.text을 문구에 표시한다 */}
                <time className="mono" dateTime={new Date(event.at).toISOString()} title={`${formatDateTime(event.at)} KST`}>{formatTime(event.at)}</time>{/* 인프라 구성 시각을 배치한다 */}
              </li> /* 인프라 구성 목록 항목을 닫는다 */
            })}{/* ProvisioningPanel의 처리 범위를 닫는다 */}
          </ol> /* 인프라 구성 순서 목록을 닫는다 */
        ) : <div className="panel-body"><ResourceMark status={{ label: '리소스 관측 대기', tone: 'muted' }} /></div>}{/* ProvisioningPanel 본문에서 앞서 받은 입력을 사용한다 */}
      </div>{/* 인프라 구성 영역을 닫는다 */}
    </section> /* 인프라 구성 구역을 닫는다 */
  ) /* ProvisioningPanel의 인수 구성을 마친다 */
} /* ProvisioningPanel의 처리 범위를 닫는다 */
