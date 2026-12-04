import { ChartNoAxesCombined, Check, Clock, FileText, LoaderCircle, Minus, PanelsTopLeft, Server, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export type Tone = 'good' | 'bad' | 'muted' | 'blue'
export type ResourceStatus = { label: string; tone: Tone; icon?: LucideIcon }

const marks = { good: Check, bad: X, muted: Minus, blue: Clock }
const serviceMarks = new Map([['NGINX', 'nginx'], ['FastAPI', 'fastapi'], ['PostgreSQL', 'postgresql']])
const monitoringMarks = new Map<string, LucideIcon>([
  ['Grafana', PanelsTopLeft], ['Loki', FileText], ['Prometheus', ChartNoAxesCombined],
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
  const mark = serviceMarks.get(names.find((name) => serviceMarks.has(name)) ?? '')
  if (mark) return <img className="flow-service-mark" src={'/service-marks/' + mark + '.svg'} alt="" width={22} height={22} />
  const Icon = monitoringMarks.get(names.find((name) => monitoringMarks.has(name)) ?? '')
  return Icon ? <Icon className="flow-service-mark" size={21} aria-hidden="true" />
    : <Server size={21} aria-hidden="true" />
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
