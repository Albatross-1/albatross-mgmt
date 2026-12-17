import { formatDateTimeWithSeconds } from '../../utils/time.ts'

export const observedNames = { incident: '실제 장애', telemetry: '수집 이상', planned: '정상 작업' }
export type ObservedCategory = keyof typeof observedNames
const reasons = {
  stopped: 'EC2 중지', terminated: 'EC2 종료', missing: '목록에서 사라짐 · 종료 미확인',
  instance_impaired: '인스턴스 상태 검사 실패', system_impaired: 'AWS 시스템 검사 실패',
  checks_ok: 'EC2 상태 검사 통과', down: '서비스 응답 실패', up: '서비스 응답 정상',
  scrape_failed: '수집 대상 응답 실패', scrape_ok: '수집 대상 응답 정상',
  link_down: '모니터링 연결 끊김', link_ok: '모니터링 연결 복구',
}
type Evidence = { at: string; code: keyof typeof reasons; source: string }
type Load = { peak: number; sustained: boolean; samples: number; last_at: string }
export type ObservedRecord = {
  id: string; stack_id: string; vpc_id: string; region: string; instance_id: string; name: string; az: string
  role: string; signal: string; category: ObservedCategory; phase: 'open' | 'terminated' | 'planned' | 'recovered'
  detected_at: string; updated_at: string; recovered_at: string | null; events: Evidence[]
  pressure: { cpu?: Load; memory?: Load }
}
export type ObservedHistory = {
  records: ObservedRecord[]; limited?: boolean; last_poll?: string | null; loading?: boolean; error?: boolean
}

export function validHistory(value: ObservedHistory & { stack_id: string; vpc_id: string | null },
                             stack: string, vpc: string | null) {
  return value?.stack_id === stack && value.vpc_id === vpc && Array.isArray(value.records)
    && value.records.every(item => item.stack_id === stack && (!vpc || item.vpc_id === vpc)
      && Object.hasOwn(observedNames, item.category) && item.events?.length > 0
      && item.events.every(event => Object.hasOwn(reasons, event.code) && Number.isFinite(Date.parse(event.at)))
      && Number.isFinite(Date.parse(item.updated_at)))
}

export function reason(event: Evidence) {
  return reasons[event.code]
}
export const time = (value: string) => formatDateTimeWithSeconds(Date.parse(value))

export function describe(item: ObservedRecord) {
  const first = item.events[0]
  const last = item.events[item.events.length - 1]
  const target = item.signal === 'ec2' ? (item.role === 'monitoring' ? '모니터링 서버' : 'EC2')
    : item.signal === 'monitor_link' ? '모니터링' : item.signal
  const event = item.phase === 'recovered' ? first : last
  const title = reason(event).startsWith(target) ? reason(event) : target + ' · ' + reason(event)
  const state = item.phase === 'planned' ? '계획된 작업' : item.phase === 'terminated' ? '재구성 필요'
    : item.phase === 'recovered' ? reason(last) : '복구 미확인'
  const labels = { cpu: 'CPU', memory: '메모리' }
  const loads = (Object.keys(labels) as (keyof typeof labels)[]).flatMap(key => {
    const measure = item.pressure[key]
    return measure ? [{ ...measure, label: labels[key] }] : []
  })
  const high = loads.filter(value => value.sustained).map(value => value.label).join('·')
  const suspected = high ? high + (['stopped', 'terminated', 'missing'].includes(first.code)
    ? ' 고부하 관측' : ' 과부하 의심') : ''
  const usage = loads.map(load => load.label + ' 최고 ' + load.peak + '% (' + load.samples + '회)').join(' · ')
  const cause = item.category === 'incident' && first.code === 'down'
    ? '원인 미확정 · 서비스 응답 실패만으로는 프로세스 종료 여부를 알 수 없습니다.' : undefined
  return { title, state, target, suspected, usage, cause }
}

export function observedRows(item: ObservedRecord) {
  const { target, state, suspected, usage, cause } = describe(item)
  const rows = [
    ['유형', observedNames[item.category]], ['서버', item.name + ' · ' + item.instance_id],
    ['위치', [item.region, item.az, item.vpc_id].filter(Boolean).join(' · ')],
    ['대상', target], ['결과', state], ['최초 관측', time(item.detected_at)],
  ]
  if (item.category === 'incident') {
    if (cause) rows.push(['중단 원인', cause])
    rows.push(['직전 90초', usage || '사용률 자료 없음'])
    if (suspected) rows.push(['부하 근거', suspected + ' · 90% 이상 3회 연속 관측, 원인 미확정'])
  }
  for (const event of item.events) rows.push([time(event.at), reason(event) + ' · ' + event.source])
  return rows
}
