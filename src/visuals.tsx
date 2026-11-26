import { Check, Clock, Minus, X } from 'lucide-react'

export type Tone = 'good' | 'bad' | 'muted' | 'blue'

const marks = { good: Check, bad: X, muted: Minus, blue: Clock }

export function StatusMark({ tone }: { tone: Tone }) {
  const Icon = marks[tone]
  return <span className={`status-mark ${tone}`} aria-hidden="true"><Icon size={12} /></span>
}
