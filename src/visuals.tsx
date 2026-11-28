import { Check, Clock, Minus, X } from 'lucide-react'

export type Tone = 'good' | 'bad' | 'muted' | 'blue'

const marks = { good: Check, bad: X, muted: Minus, blue: Clock }

export function StatusMark({ tone }: { tone: Tone }) {
  const Icon = marks[tone]
  return <span className={`status-mark ${tone}`} aria-hidden="true"><Icon size={12} /></span>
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
