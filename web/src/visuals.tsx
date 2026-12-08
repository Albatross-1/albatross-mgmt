import { Check, Clock, LoaderCircle, Minus, Server, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export type Tone = 'good' | 'bad' | 'muted' | 'blue'
export type ResourceStatus = { label: string; tone: Tone; icon?: LucideIcon }

const marks = { good: Check, bad: X, muted: Minus, blue: Clock }
const serviceMarks = new Map([
  ['NGINX', 'nginx'], ['FastAPI', 'fastapi'], ['PostgreSQL', 'postgresql'],
  ['Grafana', 'grafana'], ['Loki', 'loki'], ['Prometheus', 'prometheus'],
])

export function StatusMark({ tone, icon }: { tone: Tone; icon?: LucideIcon }) {
  const Icon = icon ?? marks[tone]
  return <span className={`status-mark ${tone}${Icon === LoaderCircle ? ' console-loading-mark' : ''}`} aria-hidden="true">
    <Icon size={icon ? 14 : 12} />
  </span>
}

export function ResourceMark({ status }: { status: ResourceStatus }) {
  const icon = status.icon ?? (status.tone === 'blue' ? LoaderCircle : undefined)
  return <span className="console-resource-mark" role="img" aria-label={status.label} title={status.label}>
    <StatusMark tone={status.tone} icon={icon} />
  </span>
}

export function WorkloadMark({ names }: { names: readonly string[] }) {
  const marks = [...new Set(names.map((name) => serviceMarks.get(name)).filter((mark) => mark !== undefined))]
  if (!marks.length) return <Server size={21} aria-hidden="true" />
  return <span className="flow-service-marks" aria-hidden="true">
    {marks.map((mark) => <img className="flow-service-mark" key={mark} src={'/service-marks/' + mark + '.svg'} alt="" width={20} height={20} />)}
  </span>
}

export function FleetStatusBar({ segments }: { segments: { tone: Tone; count: number }[] }) {
  return (
    <div className="fleet-status-bar" aria-hidden="true">
      {segments.filter(({ count }) => count > 0).map(({ tone, count }) => (
        <span key={tone} data-tone={tone} style={{ flexGrow: count }} />
      ))}
    </div>
  )
}
