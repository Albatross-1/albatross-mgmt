const number = new Intl.NumberFormat('ko-KR', { maximumSignificantDigits: 8 }) /* 지표 단위의 number을 정한다 */
const axisNumber = new Intl.NumberFormat('ko-KR', { notation: 'compact', maximumFractionDigits: 1 }) /* 지표 단위의 axisNumber을 정한다 */
const percentNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 }) /* 지표 단위의 percentNumber을 정한다 */

export function formatMetric(value: number | null, unit: string | null, compact = false) { /* 지표 단위에서 지표를 표시 형식에 맞춘다 */
  if (value === null) return '—' /* 값 값이 있는지 확인한다 */
  if (unit === '%') return percentNumber.format(value) + '%' /* unit 조건에 해당하면 여기서 결과를 반환한다 */
  return (compact ? axisNumber : number).format(value) + (unit ? ` ${unit}` : '') /* 지표 단위 처리 결과를 호출부에 반환한다 */
} /* formatMetric의 처리 범위를 닫는다 */
