import { Clock3 } from 'lucide-react'
import { intervalLabel, type MonitoringIntervals } from './monitoringIntervals'

type Props = { kind: 'metrics' | 'logs'; intervals?: MonitoringIntervals }

export function IntervalBadge({ kind, intervals }: Props) {
  const label = intervalLabel(kind, intervals)
  if (!label) return null
  return <span className="monitoring-interval" role="img" aria-label={label.title} title={label.title}>
    <Clock3 size={13} aria-hidden="true" />{label.value}
  </span>
}
