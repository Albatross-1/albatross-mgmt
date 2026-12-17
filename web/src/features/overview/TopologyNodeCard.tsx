import { Activity, Crown, Network, Server } from 'lucide-react' /* 서버 카드에 쓸 아이콘을 선택한다 */
import { formatTime } from '../../utils/time' /* 서버 카드에 필요한 time 모듈을 불러온다 */
import { ResourceMark, WorkloadMark } from '../../components/visuals' /* 서버 카드에 필요한 visuals 모듈을 불러온다 */
import type { NodeStatuses } from '../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */
import type { NodeRequestActivity } from '../../observations/requestActivity' /* requestActivity에서 타입 정보만 가져온다 */

type Compute = 'EC2' | 'VMware' /* 서버 카드에서 사용할 Compute 타입을 정의한다 */

export function NodeStatusList({ compute, statuses, requests, detail = false }: { /* 서버 카드의 NodeStatusList을 화면에 구성한다 */
  compute: Compute; statuses: NodeStatuses; requests?: NodeRequestActivity; detail?: boolean /* compute 항목에 대응하는 값을 지정한다 */
}) { /* NodeStatusList의 처리 단계를 마친다 */
  return <span className="node-status-list">{/* 서버 카드 문구를 배치한다 */}
    <span className="node-status-line" data-tone={statuses.compute.tone} title={statuses.compute.label}>{/* 서버 카드 문구를 배치한다 */}
      <Server size={16} strokeWidth={2} aria-hidden="true" /><strong>{compute} 상태</strong>{/* 서버 카드의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <ResourceMark variant="node" status={statuses.compute} />{/* 서버 카드에서 ResourceMark을 렌더링한다 */}
      {detail && statuses.compute.tone !== 'good' && <span aria-hidden="true" className="node-status-value">{statuses.compute.label}</span>}{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
      {statuses.primary && <span className="node-leader" title="DB Writer가 확인한 현재 Primary">{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
        <Crown size={13} aria-hidden="true" />리더
      </span>}{/* 1행 서버 카드의 장식 요소를 화면 읽기 순서에서 뺀다 · 서버 카드 문구를 닫는다 */}
    </span>{/* 서버 카드 문구를 닫는다 */}
    {statuses.service && <span key={requests?.recentRequest ?? 'service'} className="node-status-line node-service-state" /* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */
      data-tone={statuses.service.tone} data-recent={Boolean(requests?.recentRequest)} title={statuses.service.label}>{/* data-tone를 하위 컴포넌트에 전달한다 */}
      <Activity size={16} strokeWidth={2} aria-hidden="true" /><strong>서비스 상태</strong>{/* ‘서비스 상태’ Activity를 표시한다 */}
      <ResourceMark variant="node" status={statuses.service} />{/* 서버 카드에서 ResourceMark을 렌더링한다 */}
      {detail && statuses.service.tone !== 'good' && <span aria-hidden="true" className="node-status-value">{statuses.service.label}</span>}{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
    </span>}{/* 서버 카드 문구를 닫는다 */}
    {statuses.observed && <span className="node-status-line" data-tone="blue">{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
      <span>{statuses.observed.label}</span>{/* statuses.observed.label을 문구에 표시한다 */}
      <time className="node-status-value" dateTime={statuses.observed.at}>{formatTime(Date.parse(statuses.observed.at))}</time>{/* 서버 카드 시각을 배치한다 */}
    </span>}{/* 서버 카드 문구를 닫는다 */}
    {detail && requests && <span className="node-status-line node-request-activity">{requests.description}</span>}{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
  </span> /* 서버 카드 문구를 닫는다 */
} /* NodeStatusList의 처리 범위를 닫는다 */

export function TopologyNodeCard({ id, name, compute, workloads, statuses, privateIp, albTarget, selected, onSelect, requests }: { /* 서버 카드의 TopologyNodeCard를 화면에 구성한다 */
  id: string; name: string; compute: Compute; workloads: readonly string[]; statuses: NodeStatuses /* ID 항목에 대응하는 값을 지정한다 */
  privateIp?: string | null; albTarget: boolean; selected: boolean; onSelect: () => void; requests?: NodeRequestActivity /* 사설 IP 항목에 대응하는 값을 지정한다 */
}) { /* TopologyNodeCard의 처리 단계를 마친다 */
  const title = workloads.join(' · ') || compute /* 제목 값을 결정할 조건을 비교한다 */

  return <button type="button" id={'topology-node:' + id} className="flow-node" aria-controls="resource-inspector" /* 서버 카드 작업 버튼을 화면에 배치한다 */
    aria-pressed={selected} onClick={onSelect} /* 서버 카드에서 접근성 상태를 보조 기기에 전달한다 */
    aria-label={[title, name, privateIp ? '사설 IP ' + privateIp : undefined, albTarget ? 'ALB 등록 대상' : undefined, /* 서버 카드에서 보조 기기가 읽을 이름을 지정한다 */
      compute + ' 상태 ' + statuses.compute.label, statuses.service && '서비스 상태 ' + statuses.service.label, /* ‘상태’ 문구를 서버 카드에 포함한다 */
      statuses.primary && 'DB 리더', statuses.observed && statuses.observed.label + ' ' + formatTime(Date.parse(statuses.observed.at)), requests?.description] /* ‘리더’ 문구를 서버 카드에 포함한다 */
      .filter(Boolean).join(' · ')}>{/* 서버 카드에서 filter을 호출한다 */}
    <span className="flow-node-identity"><WorkloadMark names={workloads} /><strong>{title}</strong></span>{/* 제목을 문구에 표시한다 */}
    <span className="flow-node-meta">{/* 서버 카드 문구를 배치한다 */}
      {workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<small>{name}</small>{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
      {albTarget && <span className="flow-node-alb" title="ALB 등록 대상"><Network size={12} aria-hidden="true" />ALB</span>}{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
    </span>{/* 서버 카드 문구를 닫는다 */}
    {privateIp && <small className="flow-node-address">사설 IP <code>{privateIp}</code></small>}{/* 표시 조건에 맞는 서버 카드 내용만 렌더링한다 */}
    <NodeStatusList compute={compute} statuses={statuses} requests={requests} />{/* 서버 카드에서 NodeStatusList을 렌더링한다 */}
  </button> /* 서버 카드 버튼을 닫는다 */
} /* TopologyNodeCard의 처리 범위를 닫는다 */
