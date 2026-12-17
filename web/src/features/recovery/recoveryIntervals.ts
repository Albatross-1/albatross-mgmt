// 화면과 내려받기 자료가 동일하게 사용하는 초 단위 간격을 그대로 읽는다.
export type RecoveryRow = (string | number)[]

export type StageEvent = { kind: string; observed_at: string } | { code: string; at: string }

export function recoveryIntervals(rows: RecoveryRow[], events: StageEvent[] = []) {
  let maximum = 0
  const occurrences = new Map<string, number>()
  const stages = rows.map(([name, kst, gap], index) => {
    // 뒤늦게 합쳐진 요청 때문에 순번과 간격이 달라져도 같은 단계가 선택돼야 한다.
    const event = events[index]
    const identity = !event ? [name, kst] : 'kind' in event ? [event.kind, event.observed_at] : [event.code, event.at]
    const key = JSON.stringify(identity)
    const occurrence = occurrences.get(key) ?? 0
    occurrences.set(key, occurrence + 1)
    const seconds = index > 0 && typeof gap === 'number' && Number.isFinite(gap) && gap >= 0 ? gap : null
    if (seconds !== null) maximum = Math.max(maximum, seconds)
    const clock = String(kst).match(/\d{2}:\d{2}:\d{2}$/)?.[0] ?? '—'
    const value = seconds === null ? (index ? '—' : '시작') : seconds + '초'
    return { id: key + ':' + occurrence, name, clock, seconds, value, label: (index + 1) + '단계 · ' + name + ' · ' + kst + ' KST · ' + value }
  })
  // 4칸 눈금의 최댓값은 관측값보다 작지 않은 읽기 쉬운 정수로 잡는다.
  const unit = 10 ** Math.max(0, Math.floor(Math.log10(Math.max(1, maximum / 4))))
  const increment = ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(factor =>
    Number.isInteger(factor * unit) && factor * unit * 4 >= maximum) ?? 10) * unit
  const ticks = [4, 3, 2, 1, 0].map(n => n * increment)
  let path = ''
  let previous: { x: number; y: number } | undefined
  const points = stages.map((step, i) => {
    const x = 100 * i / Math.max(1, stages.length - 1)
    const gap = i === 0 ? 0 : step.seconds
    if (gap === null) {
      previous = undefined // 시각이 누락된 구간은 선으로 잇지 않는다.
      return { ...step, x, y: null }
    }
    const y = 100 - 100 * gap / ticks[0]
    if (previous) {
      // 두 관측값 사이에서 곡선이 실제 최댓값을 넘거나 음수로 내려가지 않는다.
      const mid = (previous.x + x) / 2
      path += ' C ' + [mid, previous.y, mid, y, x, y].join(' ')
    } else {
      path += 'M ' + x + ' ' + y
    }
    previous = { x, y }
    return { ...step, x, y }
  })
  return { stages: points, maximum, ticks, path }
}
