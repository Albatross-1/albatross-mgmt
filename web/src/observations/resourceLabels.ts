import type { AlbEdge } from './trafficData'
import type { DatabaseBackup } from './databaseBackup'

const algorithms = new Map([
  ['round_robin', '라운드 로빈 (Round Robin)'],
  ['least_outstanding_requests', '미처리 요청 최소 (Least Outstanding Requests)'],
  ['weighted_random', '가중 무작위 (Weighted Random)'],
])

export function routingLabel(groups?: AlbEdge['groups']) {
  if (!groups?.length) return '대상 그룹 없음'
  const entries = groups.map((group) => ({
    name: group.name,
    label: algorithms.get(group.load_balancing_algorithm ?? '') ?? '확인 불가',
  }))
  // 경로별 분산 방식이 다르면 각 대상 그룹을 따로 표시한다.
  if (entries.every(({ label }) => label === entries[0].label)) return entries[0].label
  return entries.map(({ name, label }) => name + ' · ' + label).join('\n')
}

export function backupScheduleLabel(schedule: DatabaseBackup['schedule'], configured?: string | null) {
  if (schedule && (schedule.status === 'inactive' || !schedule.enabled)) return '자동 실행 꺼짐'
  const rule = schedule ? schedule.on_calendar : configured
  if (!rule) return '주기 미확인'
  const daily = rule.match(/^\*-\*-\* (\d{2}:\d{2}):00 Asia\/Seoul$/)
  const label = daily ? '매일 ' + daily[1] + ' KST' : rule
  return schedule ? label : label + ' · Ansible 설정'
}

const inspectorTitles = {
  vpc: 'VPC 상세', zone: '가용 영역 상세', subnet: '서브넷 상세',
  nat: 'NAT 게이트웨이 상세', alb: 'ALB 상세', s3: 'S3 백업 상세', node: '서비스 상세',
} as const

// 노드와 네트워크 자원이 같은 패널을 쓰더라도 제목은 선택한 종류에 맞춘다.
export function inspectorTitle(kind?: keyof typeof inspectorTitles) {
  return kind ? inspectorTitles[kind] : '리소스 상세'
}

export function connectivityLabel(value?: string | null) {
  return value === 'public' ? '퍼블릭' : value === 'private' ? '프라이빗' : value
}

export function exposureLabel(value?: string | null) {
  return value === 'internet-facing' ? '인터넷 연결' : value === 'internal' ? '내부 전용' : value
}
