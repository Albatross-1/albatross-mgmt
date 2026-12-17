import { auditScopeLabels, selectedCceScopes } from '../audit/auditApi' /* 시연 화면에 필요한 auditApi 모듈을 불러온다 */
import { demoDbmsChecks, demoDbmsNodes } from './demoDbms' /* 시연 화면에 필요한 demoDbms 모듈을 불러온다 */
import type { Assessment, CceCheck, CceScope, CheckObservation, FindingGuide, FixSnippet, ScanScope, Verdict, Web16Change } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */

export type Service = { /* 시연 화면에서 사용할 Service 타입을 정의한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  evidence: string /* 판정 근거 항목에 대응하는 값을 지정한다 */
  scope?: ScopeId /* 범위 항목에 대응하는 값을 지정한다 */
} /* Service의 처리 범위를 닫는다 */

type Os = 'ubuntu' | 'rocky' /* 시연 화면에서 사용할 Os 타입을 정의한다 */
type ScopeId = Os | 'nginx' | 'fastapi' | 'postgresql' /* 시연 화면에서 사용할 ScopeId 타입을 정의한다 */

export type ServerNode = { /* 시연 화면에서 사용할 ServerNode 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name?: string /* 이름 항목에 대응하는 값을 지정한다 */
  location: string /* location 항목에 대응하는 값을 지정한다 */
  layer: 'web' | 'api' | 'db' | 'management' | 'lab' /* layer 항목에 대응하는 값을 지정한다 */
  network: string /* 네트워크 항목에 대응하는 값을 지정한다 */
  os: Os /* os 항목에 대응하는 값을 지정한다 */
  services: Service[] /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  serviceLabel?: string /* 서비스 라벨 항목에 대응하는 값을 지정한다 */
  scan: boolean /* scan 항목에 대응하는 값을 지정한다 */
  standby?: boolean /* Standby 항목에 대응하는 값을 지정한다 */
  drill?: boolean /* 훈련 항목에 대응하는 값을 지정한다 */
} /* ServerNode의 처리 범위를 닫는다 */

export const COLLECTION_MS = 4000 /* 시연 화면의 COLLECTION_MS을 정한다 */
export const RESTORE_STEPS = ['백업 가져오기', '복구 DB 시작', 'API 연결 확인'] /* 시연 화면의 복원 단계 목록을 정한다 */

export type DemoEnvironment = { /* 시연 화면에서 사용할 DemoEnvironment 타입을 정의한다 */
  nodes: ServerNode[] /* 노드 목록 항목에 대응하는 값을 지정한다 */
  initialNodeId: string /* 초기 노드 ID 항목에 대응하는 값을 지정한다 */
  cloud: { /* cloud 항목에 대응하는 값을 지정한다 */
    name: string /* 이름 항목에 대응하는 값을 지정한다 */
    region: string /* 리전 항목에 대응하는 값을 지정한다 */
    cidr: string /* CIDR 항목에 대응하는 값을 지정한다 */
    zones: { id: string; name: string }[] /* 영역 목록 항목에 대응하는 값을 지정한다 */
    ingress: { name: string; protocol: string; routes: { path: string; service: string; layer: 'web' | 'api' }[] } /* ingress 항목에 대응하는 값을 지정한다 */
    databaseRoute: { service: string; endpoint: string; primaryNodeId: string; restoreNodeId: string } /* 데이터베이스 경로 항목에 대응하는 값을 지정한다 */
  } /* DemoEnvironment의 처리 범위를 닫는다 */
  local: { id: string; name: string; network: string } /* 로컬 항목에 대응하는 값을 지정한다 */
  vpn: { name: string; detail: string } /* vpn 항목에 대응하는 값을 지정한다 */
  audit: { /* 점검 항목에 대응하는 값을 지정한다 */
    repository: string /* 저장소 항목에 대응하는 값을 지정한다 */
    revisions: Revision[] /* revisions 항목에 대응하는 값을 지정한다 */
    initialTargetIds: string[] /* 초기 대상 ID 목록 항목에 대응하는 값을 지정한다 */
    remediationNodeId: string /* remediationNodeId 항목에 대응하는 값을 지정한다 */
    guides?: Record<string, { code: string; label: string; guide: FindingGuide }> /* guides 항목에 대응하는 값을 지정한다 */
    web16?: DemoWeb16 /* web16 항목에 대응하는 값을 지정한다 */
  } /* DemoEnvironment의 처리 범위를 닫는다 */
} /* DemoEnvironment의 처리 범위를 닫는다 */

const scopeNames = { /* 시연 화면의 범위 이름 목록을 정한다 */
  ubuntu: 'Ubuntu 24.04', rocky: 'Rocky Linux 9', nginx: 'Nginx', postgresql: 'PostgreSQL', /* ubuntu 항목에 대응하는 값을 지정한다 */
} /* 시연 화면의 처리 범위를 닫는다 */

export const demoScopeLabels = auditScopeLabels /* 시연 화면의 모의 장애 범위 라벨 목록을 정한다 */

export function scopesForNode(node: ServerNode, scope: ScanScope = 'auto') { /* 노드, 범위를 받아 시연 화면의 scopesForNode 작업을 처리한다 */
  if (!node.scan) return [] /* node.scan 조건에 해당하면 여기서 결과를 반환한다 */

  return selectedCceScopes(scope, node.services.map(({ name }) => name)) /* selectedCceScopes 호출 결과를 반환한다 */
} /* scopesForNode의 처리 범위를 닫는다 */

export function demoChecks(data: DemoEnvironment): CceCheck[] { /* 데이터를 받아 시연 화면의 demoChecks 작업을 처리한다 */
  const checks: CceCheck[] = [] /* 검사 목록 항목을 모을 빈 공간을 준비한다 */
  for (const { code, label, guide } of Object.values(data.audit.guides ?? {})) { /* 시연 화면에서 { code, label, guide }를 하나씩 처리한다 */
    if (guide.method !== 'automatic') continue /* guide.method 값이 비교 기준과 일치하는지 확인한다 */
    let scope: CceScope /* let을 demoChecks 처리에 사용한다 */
    if (code.startsWith('U-') || code === 'linux.auditd.service') scope = 'linux' /* code.startsWith 값이 비교 기준과 일치하는지 확인한다 */
    else if (code.startsWith('WEB-')) scope = 'nginx' /* code.startsWith 조건에 따라 시연 화면 처리를 나눈다 */
    else if (code.startsWith('D-')) scope = 'postgresql' /* code.startsWith 조건에 따라 시연 화면 처리를 나눈다 */
    else continue /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
    checks.push({ code, scope, title: label }) /* 검사 목록에 항목을 추가한다 */
  } /* demoChecks의 처리 범위를 닫는다 */
  return checks /* 검사 목록을 호출부에 반환한다 */
} /* demoChecks의 처리 범위를 닫는다 */

export function osForNode(node: ServerNode) { /* 노드를 받아 시연 화면의 osForNode 작업을 처리한다 */
  return scopeNames[node.os] /* 시연 화면 처리 결과를 호출부에 반환한다 */
} /* osForNode의 처리 범위를 닫는다 */

export type Revision = { version: string; commit: string } /* 시연 화면에서 사용할 Revision 타입을 정의한다 */

export type JobKind = 'scan' | 'recheck' | 'web16' /* 시연 화면에서 사용할 JobKind 타입을 정의한다 */

export const JOB_STEPS = { /* 시연 화면의 작업 단계 목록을 정한다 */
  scan: [ /* scan 항목에 대응하는 값을 지정한다 */
    { title: 'OS·서비스 확인', detail: '운영체제와 설치된 서비스를 확인합니다.' }, /* ‘서비스 확인’ 문구를 시연 화면에 포함한다 */
    { title: '스크립트 전송', detail: '선택한 점검 파일을 노드로 보냅니다.' }, /* ‘스크립트 전송’ 문구를 시연 화면에 포함한다 */
    { title: 'Ansible 점검', detail: '노드별 설정을 읽고 점검 기준과 비교합니다.' }, /* ‘점검’ 문구를 시연 화면에 포함한다 */
    { title: '결과 수집', detail: '항목별 판정과 근거를 모읍니다.' }, /* ‘결과 수집’ 문구를 시연 화면에 포함한다 */
  ], /* 시연 화면의 값 구성을 마친다 */
  recheck: [ /* recheck 항목에 대응하는 값을 지정한다 */
    { title: '조치 적용', detail: '선택한 실습 노드에 승인된 변경을 적용합니다.' }, /* ‘조치 적용’ 문구를 시연 화면에 포함한다 */
    { title: '설정 재점검', detail: '같은 기준으로 조치 결과를 확인합니다.' }, /* ‘설정 재점검’ 문구를 시연 화면에 포함한다 */
    { title: '판정 수집', detail: '항목별 현재 결과를 수집합니다.' }, /* ‘판정 수집’ 문구를 시연 화면에 포함한다 */
    { title: '보고서 갱신', detail: '노드의 최신 판정과 근거를 저장합니다.' }, /* ‘보고서 갱신’ 문구를 시연 화면에 포함한다 */
  ], /* 시연 화면의 값 구성을 마친다 */
  web16: [ /* web16 항목에 대응하는 값을 지정한다 */
    { title: 'Nginx 설정 변경', detail: '승인한 WEB-16 변경을 적용합니다.' }, /* ‘설정 변경’ 문구를 시연 화면에 포함한다 */
    { title: '구문 검사 및 reload', detail: '설정 문법과 Nginx 상태를 확인합니다.' }, /* ‘구문 검사 및’ 문구를 시연 화면에 포함한다 */
    { title: 'WEB-16 재점검', detail: '로컬 HTTP 응답을 확인합니다.' }, /* ‘재점검’ 문구를 시연 화면에 포함한다 */
    { title: '현재 보고서 갱신', detail: '현재 판정과 근거를 갱신합니다.' }, /* ‘현재 보고서 갱신’ 문구를 시연 화면에 포함한다 */
  ], /* 시연 화면의 값 구성을 마친다 */
} /* 시연 화면의 처리 범위를 닫는다 */

export type Job = { /* 시연 화면에서 사용할 Job 타입을 정의한다 */
  kind: JobKind /* 유형 항목에 대응하는 값을 지정한다 */
  revision: Revision /* 리비전 항목에 대응하는 값을 지정한다 */
  targetIds: string[] /* 대상 ID 목록 항목에 대응하는 값을 지정한다 */
  scope?: ScanScope /* 범위 항목에 대응하는 값을 지정한다 */
  stage: number /* stage 항목에 대응하는 값을 지정한다 */
  reportId?: string /* 보고서 ID 항목에 대응하는 값을 지정한다 */
} /* Job의 처리 범위를 닫는다 */

export type Finding = { /* 시연 화면에서 사용할 Finding 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  nodeId: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  scope: string /* 범위 항목에 대응하는 값을 지정한다 */
  label: string /* 라벨 항목에 대응하는 값을 지정한다 */
  status: Verdict /* 상태 항목에 대응하는 값을 지정한다 */
  assessment: Assessment /* assessment 항목에 대응하는 값을 지정한다 */
  evidence: string /* 판정 근거 항목에 대응하는 값을 지정한다 */
  checkedAt: number /* 확인 시각 항목에 대응하는 값을 지정한다 */
  code?: string /* 코드 항목에 대응하는 값을 지정한다 */
  guide?: FindingGuide /* guide 항목에 대응하는 값을 지정한다 */
  verdict_reason?: string | null /* verdict_reason 항목에 대응하는 값을 지정한다 */
  observations?: CheckObservation[] /* 관측 목록 항목에 대응하는 값을 지정한다 */
  fix_snippet?: FixSnippet | null /* fix_snippet 항목에 대응하는 값을 지정한다 */
} /* Finding의 처리 범위를 닫는다 */

export { demoDbmsNodes } /* 내보내기를 시연 화면 처리에 사용한다 */

export type Report = { /* 시연 화면에서 사용할 Report 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  createdAt: number /* 생성 시각 항목에 대응하는 값을 지정한다 */
  targetIds: string[] /* 대상 ID 목록 항목에 대응하는 값을 지정한다 */
  revision: Revision /* 리비전 항목에 대응하는 값을 지정한다 */
  scope: ScanScope /* 범위 항목에 대응하는 값을 지정한다 */
  kind: JobKind /* 유형 항목에 대응하는 값을 지정한다 */
  findings: Finding[] /* 항목별 판정 항목에 대응하는 값을 지정한다 */
} /* Report의 처리 범위를 닫는다 */

export type DemoWeb16 = { /* 시연 화면에서 사용할 DemoWeb16 타입을 정의한다 */
  nodeId: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  plan: Web16Change /* 계획 항목에 대응하는 값을 지정한다 */
  afterEvidence: string /* 변경 후 판정 근거 항목에 대응하는 값을 지정한다 */
} /* DemoWeb16의 처리 범위를 닫는다 */

export function makeReport(environment: DemoEnvironment, job: Job, sequence: number, labFixed: boolean, web16Fixed: boolean, createdAt = Date.now()): Report { /* 실행 환경, 작업을 받아 시연 화면의 makeReport 작업을 처리한다 */
  const findings: Finding[] = [] /* 항목별 판정 항목을 모을 빈 공간을 준비한다 */
  const scope = job.scope ?? 'auto' /* 시연 화면의 범위를 정한다 */

  for (const node of environment.nodes.filter(({ id }) => job.targetIds.includes(id))) { /* 시연 화면에서 노드를 하나씩 처리한다 */
    const check = (scopeId: keyof typeof scopeNames, key: string, label: string, status: Verdict, evidence: string, assessment: Assessment = 'automatic') => { /* 시연 화면에서 사용할 검사 함수를 정의한다 */
      const guide = environment.audit.guides?.[key] /* 시연 화면의 guide를 정한다 */
      findings.push({ id: `${node.id}-${key}`, nodeId: node.id, scope: scopeNames[scopeId], label, status, assessment, /* 항목별 판정에 항목을 추가한다 */
        evidence, checkedAt: createdAt, ...guide }) /* 판정 근거를 관련 항목에 포함한다 */
    } /* check의 처리 범위를 닫는다 */

    if (scope === 'auto' || scope === 'linux') { /* 범위 값이 비교 기준과 일치하는지 확인한다 */
      const auditActive = node.id !== environment.audit.remediationNodeId || labFixed /* 점검 활성 값을 결정할 조건을 비교한다 */
      check(node.os, 'auditd', '감사 서비스 활성화', auditActive ? 'pass' : 'fail', auditActive ? 'auditd.service active' : 'auditd.service inactive') /* 시연 화면에서 check을 호출한다 */
    } else if (!node.services.some((service) => service.scope === scope)) { /* node.services.some 값이 비교 기준과 일치하는지 확인한다 */
      check(scope, 'service', '서비스 점검 대상 확인', 'unknown', '데모 인벤토리에 선택한 서비스가 없습니다.', 'not_applicable') /* 시연 화면에서 check을 호출한다 */
    } /* makeReport의 처리 범위를 닫는다 */

    for (const service of node.services) { /* 시연 화면에서 서비스를 하나씩 처리한다 */
      if (scope !== 'auto' && service.scope !== scope) continue /* 범위 값이 비교 기준과 일치하는지 확인한다 */
      switch (service.scope) { /* 시연 화면 입력값에 따라 처리할 경우를 나눈다 */
        case 'nginx': { /* 'nginx' 값에 해당하는 처리를 선택한다 */
          const scenario = environment.audit.web16 /* 시연 화면의 scenario를 정한다 */
          if (scenario?.nodeId === node.id) { /* scenario 값이 비교 기준과 일치하는지 확인한다 */
            check('nginx', 'tokens', '서버 버전 표시 제한', web16Fixed ? 'pass' : scenario.plan.before.status, /* 시연 화면에서 check을 호출한다 */
              web16Fixed ? scenario.afterEvidence : scenario.plan.before.evidence) /* web16Fixed를 makeReport 처리에 사용한다 */
          } else { /* 시연 화면에서 앞 조건에 해당하지 않는 경우를 처리한다 */
            check('nginx', 'tokens', '서버 버전 표시 제한', 'pass', 'nginx.conf · server_tokens off') /* 시연 화면에서 check을 호출한다 */
          } /* makeReport의 처리 범위를 닫는다 */
          break /* 시연 화면의 현재 반복을 끝낸다 */
        } /* makeReport의 처리 범위를 닫는다 */
        case 'postgresql': { /* 'postgresql' 값에 해당하는 처리를 선택한다 */
          check('postgresql', 'auth', 'PostgreSQL 비밀번호 저장 방식', 'pass', '기본값 scram-sha-256 · SCRAM이 아닌 비밀번호 0개') /* 시연 화면에서 check을 호출한다 */
          const dbms = demoDbmsNodes[node.id] /* 지정한 위치에서 DBMS을 읽는다 */
          for (const item of dbms ? demoDbmsChecks(dbms.role) : []) { /* 시연 화면에서 항목을 하나씩 처리한다 */
            findings.push({ ...item, id: `${node.id}-${item.code}`, nodeId: node.id, scope: scopeNames.postgresql, checkedAt: createdAt }) /* 항목별 판정에 항목을 추가한다 */
          } /* makeReport의 처리 범위를 닫는다 */
          break /* 시연 화면의 현재 반복을 끝낸다 */
        } /* makeReport의 처리 범위를 닫는다 */
      } /* makeReport의 처리 범위를 닫는다 */
    } /* makeReport의 처리 범위를 닫는다 */
  } /* makeReport의 처리 범위를 닫는다 */

  return { /* 시연 화면 처리 결과를 호출부에 반환한다 */
    id: `CCE-${String(sequence).padStart(3, '0')}`, /* ID 항목에 대응하는 값을 지정한다 */
    createdAt, /* 생성 시각을 관련 항목에 포함한다 */
    targetIds: job.targetIds, /* 대상 ID 목록 항목에 대응하는 값을 지정한다 */
    revision: job.revision, /* 리비전 항목에 대응하는 값을 지정한다 */
    scope, /* 범위를 관련 항목에 포함한다 */
    kind: job.kind, /* 유형 항목에 대응하는 값을 지정한다 */
    findings, /* 항목별 판정을 관련 항목에 포함한다 */
  } /* makeReport의 처리 범위를 닫는다 */
} /* makeReport의 처리 범위를 닫는다 */

export function saveDemoReport(reports: Report[], report: Report): Report[] { /* 시연 화면에서 모의 장애 보고서를 저장한다 */
  const scanned = new Set(report.targetIds) /* scanned 항목의 중복을 없앤다 */
  const scannedScopes = new Set(report.findings.map(({ nodeId, scope }) => `${nodeId}:${scope}`)) /* scannedScopes 항목의 중복을 없앤다 */
  const otherScopes = report.scope === 'auto' ? [] : reports.filter((item) => item.revision.commit === report.revision.commit) /* otherScopes 조건에 맞는 항목만 남긴다 */
    .flatMap((item) => item.findings.filter(({ nodeId, scope }) => scanned.has(nodeId) && !scannedScopes.has(`${nodeId}:${scope}`))) /* 시연 화면에서 flatMap을 호출한다 */
  const current = reports.map((item) => ({ /* 각 항목을 변환해 현재를 만든다 */
    ...item, /* 시연 화면에서 앞 단계의 결과에 item, 처리를 이어 간다 */
    targetIds: item.targetIds.filter((id) => !scanned.has(id)), /* 대상 ID 목록 항목에 대응하는 값을 지정한다 */
    findings: item.findings.filter(({ nodeId }) => !scanned.has(nodeId)), /* 항목별 판정 항목에 대응하는 값을 지정한다 */
  })) /* saveDemoReport의 처리 범위를 닫는다 */
  return [{ ...report, findings: [...report.findings, ...otherScopes] }, ...current.filter(({ targetIds }) => targetIds.length > 0)] /* 시연 화면 처리 결과를 호출부에 반환한다 */
} /* saveDemoReport의 처리 범위를 닫는다 */

export function initialReport(environment: DemoEnvironment) { /* 실행 환경을 받아 시연 화면의 initialReport 작업을 처리한다 */
  const { initialTargetIds, revisions } = environment.audit /* 시연 화면의 초기 대상 ID 목록을 정한다 */
  return makeReport(environment, { kind: 'scan', targetIds: initialTargetIds, revision: revisions[0], stage: 0 }, 1, false, false, Date.now() - 15 * 60_000) /* makeReport 호출 결과를 반환한다 */
} /* initialReport의 처리 범위를 닫는다 */

export type Alert = { at: number; nodeId: string; running: boolean } /* 시연 화면에서 사용할 Alert 타입을 정의한다 */
export type DrillCollection = { downNodes: ReadonlySet<string>; alerts: Alert[] } /* 시연 화면에서 사용할 DrillCollection 타입을 정의한다 */

export { formatDateTime, formatTime } from '../../utils/time' /* 내보내기를 시연 화면 처리에 사용한다 */
