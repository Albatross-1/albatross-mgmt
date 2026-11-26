import type { FindingGuide } from './auditApi'

export type Service = {
  name: string
  evidence: string
  scope?: ScopeId
}

type Os = 'ubuntu' | 'rocky'
type ScopeId = Os | 'nginx' | 'fastapi' | 'postgresql'

export type ServerNode = {
  id: string
  name?: string
  location: string
  layer: 'web' | 'api' | 'db' | 'management' | 'lab'
  network: string
  os: Os
  services: Service[]
  serviceLabel?: string
  scan: boolean
  standby?: boolean
  drill?: boolean
}

export const COLLECTION_MS = 4000
export const RESTORE_STEPS = ['백업 가져오기', '복구 DB 시작', 'API 연결 확인']

export type DemoEnvironment = {
  nodes: ServerNode[]
  initialNodeId: string
  cloud: {
    name: string
    region: string
    cidr: string
    zones: { id: string; name: string }[]
    ingress: { name: string; protocol: string; routes: { path: string; service: string; layer: 'web' | 'api' }[] }
    databaseRoute: { service: string; endpoint: string; primaryNodeId: string; restoreNodeId: string }
  }
  local: { id: string; name: string; network: string }
  vpn: { name: string; detail: string }
  audit: {
    repository: string
    revisions: Revision[]
    initialTargetIds: string[]
    remediationNodeId: string
    guides?: Record<string, { code: string; label: string; guide: FindingGuide }>
  }
  costs: { project: string; services: string[]; days: { date: string; cents: number[] }[] }
}

const SCOPES = {
  ubuntu: { label: 'Ubuntu 24.04', script: 'ubuntu-24.04-audit.sh' },
  rocky: { label: 'Rocky Linux 9', script: 'rocky-9-audit.sh' },
  nginx: { label: 'Nginx', script: 'nginx-audit.sh' },
  fastapi: { label: 'FastAPI 설정', script: 'fastapi-config-audit.sh' },
  postgresql: { label: 'PostgreSQL', script: 'postgresql-audit.sh' },
}

export function scopesForNode(node: ServerNode) {
  if (!node.scan) return []

  return [SCOPES[node.os], ...node.services.flatMap((service) => service.scope ? [SCOPES[service.scope]] : [])]
}

export function osForNode(node: ServerNode) {
  return SCOPES[node.os].label
}

export type Revision = { version: string; commit: string }

export type JobKind = 'scan' | 'recheck'

export const JOB_STEPS = {
  scan: [
    { title: '스크립트 배포', detail: 'OS와 서비스에 맞는 파일을 선택합니다.' },
    { title: 'Ansible 점검', detail: '노드별 설정을 읽고 점검 기준과 비교합니다.' },
    { title: '결과 수집', detail: '항목별 판정과 근거를 모읍니다.' },
    { title: '보고서 생성', detail: '대상 노드와 스크립트 버전을 기록합니다.' },
  ],
  recheck: [
    { title: '조치 적용', detail: '선택한 실습 노드에 승인된 변경을 적용합니다.' },
    { title: '설정 재점검', detail: '같은 기준으로 조치 결과를 확인합니다.' },
    { title: '판정 비교', detail: '조치 전후의 항목별 결과를 비교합니다.' },
    { title: '보고서 생성', detail: '새 결과를 원본 점검과 연결합니다.' },
  ],
}

export type Job = {
  kind: JobKind
  revision: Revision
  targetIds: string[]
  stage: number
  reportId?: string
}

export type Finding = {
  id: string
  nodeId: string
  scope: string
  label: string
  passed: boolean
  evidence: string
  code?: string
  guide?: FindingGuide
}

export type Report = {
  id: string
  createdAt: number
  targetIds: string[]
  revision: Revision
  findings: Finding[]
}

export function makeReport(environment: DemoEnvironment, job: Job, sequence: number, labFixed: boolean, createdAt = Date.now()): Report {
  const findings: Finding[] = []

  for (const node of environment.nodes.filter(({ id }) => job.targetIds.includes(id))) {
    const check = (scope: ScopeId, key: string, label: string, passed: boolean, evidence: string) => {
      const guide = environment.audit.guides?.[key]
      findings.push({ id: `${node.id}-${key}`, nodeId: node.id, scope: SCOPES[scope].label, label, passed, evidence, ...guide })
    }

    const auditActive = node.id !== environment.audit.remediationNodeId || labFixed
    check(node.os, 'ssh', 'SSH root 직접 로그인 제한', true, 'PermitRootLogin no')
    check(node.os, 'auditd', '감사 서비스 활성화', auditActive, auditActive ? 'auditd.service active' : 'auditd.service inactive')

    for (const service of node.services) {
      switch (service.scope) {
        case 'nginx':
          check('nginx', 'tokens', '서버 버전 표시 제한', true, 'nginx.conf · server_tokens off')
          break
        case 'fastapi':
          check('fastapi', 'reload', '운영 자동 재로드 비활성화', true, 'Uvicorn 배포 설정 · reload=false')
          break
        case 'postgresql':
          check('postgresql', 'auth', 'PostgreSQL 비밀번호 저장 방식', true, '기본값 scram-sha-256 · SCRAM이 아닌 비밀번호 0개')
          break
      }
    }
  }

  return {
    id: `CCE-${String(sequence).padStart(3, '0')}`,
    createdAt,
    targetIds: job.targetIds,
    revision: job.revision,
    findings,
  }
}

export function saveDemoReport(reports: Report[], report: Report): Report[] {
  const scanned = new Set(report.targetIds)
  const current = reports.map((item) => ({
    ...item,
    targetIds: item.targetIds.filter((id) => !scanned.has(id)),
    findings: item.findings.filter(({ nodeId }) => !scanned.has(nodeId)),
  }))
  return [report, ...current.filter(({ targetIds }) => targetIds.length > 0)]
}

export function initialReport(environment: DemoEnvironment) {
  const { initialTargetIds, revisions } = environment.audit
  return makeReport(environment, { kind: 'scan', targetIds: initialTargetIds, revision: revisions[0], stage: 0 }, 1, false, Date.now() - 15 * 60_000)
}

export type Alert = { at: number; nodeId: string; running: boolean }
export type DrillCollection = { downNodes: ReadonlySet<string>; alerts: Alert[] }

export { formatDateTime, formatTime } from './time'
