const number = new Intl.NumberFormat('ko-KR', { maximumSignificantDigits: 8 })
const axisNumber = new Intl.NumberFormat('ko-KR', { notation: 'compact', maximumFractionDigits: 1 })
const percentNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })

export function formatMetric(value: number | null, unit: string | null, compact = false) {
  if (value === null) return '—'
  if (unit === '%') return percentNumber.format(value) + '%'
  return (compact ? axisNumber : number).format(value) + (unit ? ` ${unit}` : '')
}
