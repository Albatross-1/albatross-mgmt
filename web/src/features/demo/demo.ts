import { auditScopeLabels, selectedCceScopes } from '../audit/auditApi'
import { demoDbmsChecks, demoDbmsNodes } from './demoDbms'
import type { Assessment, CceCheck, CceScope, CheckObservation, FindingGuide, FixSnippet, ScanScope, Verdict, Web16Change } from '../audit/auditApi'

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
    web16?: DemoWeb16
  }
  costs: { project: string; services: string[]; days: { date: string; cents: number[] }[] }
}

const scopeNames = {
  ubuntu: 'Ubuntu 24.04', rocky: 'Rocky Linux 9', nginx: 'Nginx', postgresql: 'PostgreSQL',
}

export const demoScopeLabels = auditScopeLabels

export function scopesForNode(node: ServerNode, scope: ScanScope = 'auto') {
  if (!node.scan) return []

  return selectedCceScopes(scope, node.services.map(({ name }) => name))
}

export function demoChecks(data: DemoEnvironment): CceCheck[] {
  const checks: CceCheck[] = []
  for (const { code, label, guide } of Object.values(data.audit.guides ?? {})) {
    if (guide.method !== 'automatic') continue
    let scope: CceScope
    if (code.startsWith('U-') || code === 'linux.auditd.service') scope = 'linux'
    else if (code.startsWith('WEB-')) scope = 'nginx'
    else if (code.startsWith('D-')) scope = 'postgresql'
    else continue
    checks.push({ code, scope, title: label })
  }
  return checks
}

export function osForNode(node: ServerNode) {
  return scopeNames[node.os]
}

export type Revision = { version: string; commit: string }

export type JobKind = 'scan' | 'recheck' | 'web16'

export const JOB_STEPS = {
  scan: [
    { title: 'OS·서비스 확인', detail: '운영체제와 설치된 서비스를 확인합니다.' },
    { title: '스크립트 전송', detail: '선택한 점검 파일을 노드로 보냅니다.' },
    { title: 'Ansible 점검', detail: '노드별 설정을 읽고 점검 기준과 비교합니다.' },
    { title: '결과 수집', detail: '항목별 판정과 근거를 모읍니다.' },
  ],
  recheck: [
    { title: '조치 적용', detail: '선택한 실습 노드에 승인된 변경을 적용합니다.' },
    { title: '설정 재점검', detail: '같은 기준으로 조치 결과를 확인합니다.' },
    { title: '판정 수집', detail: '항목별 현재 결과를 수집합니다.' },
    { title: '보고서 갱신', detail: '노드의 최신 판정과 근거를 저장합니다.' },
  ],
  web16: [
    { title: 'Nginx 설정 변경', detail: '승인한 WEB-16 변경을 적용합니다.' },
    { title: '구문 검사 및 reload', detail: '설정 문법과 Nginx 상태를 확인합니다.' },
    { title: 'WEB-16 재점검', detail: '로컬 HTTP 응답을 확인합니다.' },
    { title: '현재 보고서 갱신', detail: '현재 판정과 근거를 갱신합니다.' },
  ],
}

export type Job = {
  kind: JobKind
  revision: Revision
  targetIds: string[]
  scope?: ScanScope
  stage: number
  reportId?: string
}

export type Finding = {
  id: string
  nodeId: string
  scope: string
  label: string
  status: Verdict
  assessment: Assessment
  evidence: string
  checkedAt: number
  code?: string
  guide?: FindingGuide
  verdict_reason?: string | null
  observations?: CheckObservation[]
  fix_snippet?: FixSnippet | null
}

export { demoDbmsNodes }

export type Report = {
  id: string
  createdAt: number
  targetIds: string[]
  revision: Revision
  scope: ScanScope
  kind: JobKind
  findings: Finding[]
}

export type DemoWeb16 = {
  nodeId: string
  plan: Web16Change
  afterEvidence: string
}

export function makeReport(environment: DemoEnvironment, job: Job, sequence: number, labFixed: boolean, web16Fixed: boolean, createdAt = Date.now()): Report {
  const findings: Finding[] = []
  const scope = job.scope ?? 'auto'

  for (const node of environment.nodes.filter(({ id }) => job.targetIds.includes(id))) {
    const check = (scopeId: keyof typeof scopeNames, key: string, label: string, status: Verdict, evidence: string, assessment: Assessment = 'automatic') => {
      const guide = environment.audit.guides?.[key]
      findings.push({ id: `${node.id}-${key}`, nodeId: node.id, scope: scopeNames[scopeId], label, status, assessment,
        evidence, checkedAt: createdAt, ...guide })
    }

    if (scope === 'auto' || scope === 'linux') {
      const auditActive = node.id !== environment.audit.remediationNodeId || labFixed
      check(node.os, 'auditd', '감사 서비스 활성화', auditActive ? 'pass' : 'fail', auditActive ? 'auditd.service active' : 'auditd.service inactive')
    } else if (!node.services.some((service) => service.scope === scope)) {
      check(scope, 'service', '서비스 점검 대상 확인', 'unknown', '데모 인벤토리에 선택한 서비스가 없습니다.', 'not_applicable')
    }

    for (const service of node.services) {
      if (scope !== 'auto' && service.scope !== scope) continue
      switch (service.scope) {
        case 'nginx': {
          const scenario = environment.audit.web16
          if (scenario?.nodeId === node.id) {
            check('nginx', 'tokens', '서버 버전 표시 제한', web16Fixed ? 'pass' : scenario.plan.before.status,
              web16Fixed ? scenario.afterEvidence : scenario.plan.before.evidence)
          } else {
            check('nginx', 'tokens', '서버 버전 표시 제한', 'pass', 'nginx.conf · server_tokens off')
          }
          break
        }
        case 'postgresql': {
          check('postgresql', 'auth', 'PostgreSQL 비밀번호 저장 방식', 'pass', '기본값 scram-sha-256 · SCRAM이 아닌 비밀번호 0개')
          const dbms = demoDbmsNodes[node.id]
          for (const item of dbms ? demoDbmsChecks(dbms.role) : []) {
            findings.push({ ...item, id: `${node.id}-${item.code}`, nodeId: node.id, scope: scopeNames.postgresql, checkedAt: createdAt })
          }
          break
        }
      }
    }
  }

  return {
    id: `CCE-${String(sequence).padStart(3, '0')}`,
    createdAt,
    targetIds: job.targetIds,
    revision: job.revision,
    scope,
    kind: job.kind,
    findings,
  }
}

export function saveDemoReport(reports: Report[], report: Report): Report[] {
  const scanned = new Set(report.targetIds)
  const scannedScopes = new Set(report.findings.map(({ nodeId, scope }) => `${nodeId}:${scope}`))
  const otherScopes = report.scope === 'auto' ? [] : reports.filter((item) => item.revision.commit === report.revision.commit)
    .flatMap((item) => item.findings.filter(({ nodeId, scope }) => scanned.has(nodeId) && !scannedScopes.has(`${nodeId}:${scope}`)))
  const current = reports.map((item) => ({
    ...item,
    targetIds: item.targetIds.filter((id) => !scanned.has(id)),
    findings: item.findings.filter(({ nodeId }) => !scanned.has(nodeId)),
  }))
  return [{ ...report, findings: [...report.findings, ...otherScopes] }, ...current.filter(({ targetIds }) => targetIds.length > 0)]
}

export function initialReport(environment: DemoEnvironment) {
  const { initialTargetIds, revisions } = environment.audit
  return makeReport(environment, { kind: 'scan', targetIds: initialTargetIds, revision: revisions[0], stage: 0 }, 1, false, false, Date.now() - 15 * 60_000)
}

export type Alert = { at: number; nodeId: string; running: boolean }
export type DrillCollection = { downNodes: ReadonlySet<string>; alerts: Alert[] }

export { formatDateTime, formatTime } from '../../utils/time'
