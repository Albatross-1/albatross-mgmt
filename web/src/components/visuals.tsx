import { Check, CircleX, Clock, Clock3, LoaderCircle, Minus, Server, X } from 'lucide-react' /* 상태 아이콘에 쓸 아이콘을 선택한다 */
import type { LucideIcon } from 'lucide-react' /* lucide-react에서 타입 정보만 가져온다 */

export type Tone = 'good' | 'bad' | 'muted' | 'blue' /* 상태 아이콘에서 사용할 Tone 타입을 정의한다 */
export type ResourceStatus = { label: string; tone: Tone; icon?: LucideIcon } /* 상태 아이콘에서 사용할 ResourceStatus 타입을 정의한다 */

const marks = { good: Check, bad: X, muted: Minus, blue: Clock } /* 상태 아이콘의 marks을 정한다 */
const serviceMarks = new Map([ /* serviceMarks 항목을 키별로 관리한다 */
  ['NGINX', 'nginx'], ['FastAPI', 'fastapi'], ['PostgreSQL', 'postgresql'], /* Nginx을 상태 아이콘 처리에 사용한다 */
  ['Grafana', 'grafana'], ['Loki', 'loki'], ['Prometheus', 'prometheus'], /* Grafana를 상태 아이콘 처리에 사용한다 */
]) /* 상태 아이콘의 값 구성을 마친다 */

export function StatusMark({ tone, icon }: { tone: Tone; icon?: LucideIcon }) { /* 상태 아이콘의 StatusMark을 화면에 구성한다 */
  const Icon = icon ?? marks[tone] /* 상태 아이콘의 아이콘을 정한다 */
  return <span className={`status-mark ${tone}${Icon === LoaderCircle ? ' console-loading-mark' : ''}`} aria-hidden="true">{/* 상태 아이콘의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <Icon size={icon ? 14 : 12} />{/* 상태 아이콘에서 Icon을 렌더링한다 */}
  </span> /* 상태 아이콘 문구를 닫는다 */
} /* StatusMark의 처리 범위를 닫는다 */

const nodeIcons = { good: Check, bad: CircleX, warning: Clock3, blue: Clock3, muted: Minus } /* 상태 아이콘의 nodeIcons을 정한다 */
type MarkProps = /* 상태 아이콘에서 사용할 MarkProps 타입을 정의한다 */
  | { variant?: 'resource'; status: ResourceStatus } /* variant을 MarkProps 처리에 사용한다 */
  | { variant: 'node'; status: { label: string; tone: keyof typeof nodeIcons; icon?: LucideIcon } } /* variant을 MarkProps 처리에 사용한다 */

export function ResourceMark({ status, variant }: MarkProps) { /* 상태 아이콘의 ResourceMark을 화면에 구성한다 */
  if (variant === 'node') { /* variant 값이 비교 기준과 일치하는지 확인한다 */
    const Icon = status.icon ?? nodeIcons[status.tone] /* 상태 아이콘의 아이콘을 정한다 */
    return <span className="node-state-icon" role="img" aria-label={status.label} title={status.label}>{/* 상태 아이콘 문구를 배치한다 */}
      <Icon size={16} strokeWidth={2.25} aria-hidden="true" />{/* 상태 아이콘의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    </span> /* 상태 아이콘 문구를 닫는다 */
  } /* ResourceMark의 처리 범위를 닫는다 */
  const icon = status.icon ?? (status.tone === 'blue' ? LoaderCircle : undefined) /* 아이콘 값을 결정할 조건을 비교한다 */
  return <span className="console-resource-mark" role="img" aria-label={status.label} title={status.label}>{/* 상태 아이콘 문구를 배치한다 */}
    <StatusMark tone={status.tone} icon={icon} />{/* 상태 아이콘에서 StatusMark을 렌더링한다 */}
  </span> /* 상태 아이콘 문구를 닫는다 */
} /* ResourceMark의 처리 범위를 닫는다 */

export function WorkloadMark({ names }: { names: readonly string[] }) { /* 상태 아이콘의 WorkloadMark을 화면에 구성한다 */
  const marks = [...new Set(names.map((name) => serviceMarks.get(name)).filter((mark) => mark !== undefined))] /* marks 항목의 중복을 없앤다 */
  if (!marks.length) return <Server size={21} aria-hidden="true" /> /* marks.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <span className="flow-service-marks" aria-hidden="true">{/* 상태 아이콘의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    {marks.map((mark) => <img className="flow-service-mark" key={mark} src={'/service-marks/' + mark + '.svg'} alt="" width={20} height={20} />)}{/* marks을 순서대로 화면에 표시한다 */}
  </span> /* 상태 아이콘 문구를 닫는다 */
} /* WorkloadMark의 처리 범위를 닫는다 */

export function FleetStatusBar({ segments }: { segments: { tone: Tone; count: number }[] }) { /* 상태 아이콘의 FleetStatusBar을 화면에 구성한다 */
  return ( /* 상태 아이콘 처리 결과를 호출부에 반환한다 */
    <div className="fleet-status-bar" aria-hidden="true">{/* 상태 아이콘의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      {segments.filter(({ count }) => count > 0).map(({ tone, count }) => ( /* 상태 아이콘에서 사용할 콜백의 입력과 동작을 지정한다 */
        <span key={tone} data-tone={tone} style={{ flexGrow: count }} /> /* 상태 아이콘 문구를 배치한다 */
      ))}{/* FleetStatusBar의 처리 범위를 닫는다 */}
    </div> /* 상태 아이콘 영역을 닫는다 */
  ) /* FleetStatusBar의 인수 구성을 마친다 */
} /* FleetStatusBar의 처리 범위를 닫는다 */
