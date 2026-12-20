import type { Assessment, AuditDetail, AuditRun, DbmsRole, Finding, Verdict } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

export const verdicts = { /* 보고서 문서의 verdicts을 정한다 */
  pass: { label: '양호', tone: 'good' }, /* pass 값에 표시할 문구를 연결한다 */
  fail: { label: '취약', tone: 'bad' }, /* fail 값에 표시할 문구를 연결한다 */
  unknown: { label: '미확인', tone: 'muted' }, /* 미확인 값에 표시할 문구를 연결한다 */
} satisfies Record<Verdict, { label: string; tone: Tone }> /* 보고서 문서의 처리 단계를 마친다 */

export const assessmentLabels = { /* 보고서 문서의 assessmentLabels을 정한다 */
  automatic: '자동 판정', /* 자동 값에 표시할 문구를 연결한다 */
  manual: '수동 확인', /* 수동 값에 표시할 문구를 연결한다 */
  not_applicable: '해당 없음', /* not_applicable 값에 표시할 문구를 연결한다 */
  error: '실행 오류', /* 오류 값에 표시할 문구를 연결한다 */
} satisfies Record<Assessment, string> /* 보고서 문서의 처리 단계를 마친다 */

export type ReportAsset = { /* 보고서 문서에서 사용할 ReportAsset 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  platform: string /* platform 항목에 대응하는 값을 지정한다 */
  address?: string | null /* 주소 항목에 대응하는 값을 지정한다 */
  services: string[] /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  role?: DbmsRole | null /* 역할 항목에 대응하는 값을 지정한다 */
  instanceId?: string | null /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
} /* ReportAsset의 처리 범위를 닫는다 */

export type ReportRow = Finding & { id: string; assetId: string } /* 보고서 문서에서 사용할 ReportRow 타입을 정의한다 */

export type ReportDocument = { /* 보고서 문서에서 사용할 ReportDocument 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  createdAt: number /* 생성 시각 항목에 대응하는 값을 지정한다 */
  revision: string /* 리비전 항목에 대응하는 값을 지정한다 */
  sources?: { name: string; revision: string }[]
  scope: string /* 범위 항목에 대응하는 값을 지정한다 */
  demo?: boolean /* 모의 장애 항목에 대응하는 값을 지정한다 */
  assets: ReportAsset[] /* assets 항목에 대응하는 값을 지정한다 */
  rows: ReportRow[] /* 조회한 행 항목에 대응하는 값을 지정한다 */
} /* ReportDocument의 처리 범위를 닫는다 */

// The API orders attempts newest first, including retries for the same server.
export function latestReportsByNode(runs: readonly AuditRun[]): AuditRun[] { /* 실행 목록을 받아 보고서 문서의 latestReportsByNode 작업을 처리한다 */
  const reports = new Map<string, AuditRun>() /* 보고서 목록 항목을 키별로 관리한다 */
  for (const run of runs) { /* 보고서 문서에서 실행을 하나씩 처리한다 */
    if (run.state === 'succeeded' && !reports.has(run.node_id)) reports.set(run.node_id, run) /* run.state 값이 비교 기준과 일치하는지 확인한다 */
  } /* latestReportsByNode의 처리 범위를 닫는다 */
  return [...reports.values()] /* 보고서 문서 처리 결과를 호출부에 반환한다 */
} /* latestReportsByNode의 처리 범위를 닫는다 */

// 보고서와 내보내기는 팀 점검 코드만 공유한다. 서버별 감사 서비스 상태는 별도로 다룬다.
export function isKisaControl(code?: string) {
  return !!code && /^(?:U|WEB|D)-[0-9]{2}$/.test(code)
}

export function reportRow(assetId: string, item: Finding): ReportRow {
  return { ...item, id: [assetId, item.scope, item.code].join(':'), assetId }
}

// 이전 API가 보관 여부를 알려주지 않을 때만 현재 카탈로그와 비교한다.
export function reportVersionAvailable(detail: AuditDetail, currentRevision?: string) {
  return detail.snapshot_available ?? (Boolean(currentRevision) && currentRevision === detail.revision)
}

export function savedReport(detail: AuditDetail, scope: string, instanceId?: string | null): ReportDocument | undefined { /* 상세 정보, 범위를 받아 보고서 문서의 savedReport 작업을 처리한다 */
  if (!detail.report) return /* detail.report 조건이 성립하지 않는 경우를 처리한다 */
  const asset: ReportAsset = { /* 보고서 문서의 asset을 정한다 */
    id: detail.node_id, /* ID 항목에 대응하는 값을 지정한다 */
    name: detail.node_name, /* 이름 항목에 대응하는 값을 지정한다 */
    platform: detail.report.platform.label, /* platform 항목에 대응하는 값을 지정한다 */
    address: detail.report.address, /* 주소 항목에 대응하는 값을 지정한다 */
    services: [...new Set(detail.report.services.map(({ name }) => name))], /* 서비스 목록 항목에 대응하는 값을 지정한다 */
    ...(detail.report.dbms_role ? { role: detail.report.dbms_role } : {}), /* 보고서 문서에서 를 호출한다 */
    ...(instanceId ? { instanceId } : {}), /* 보고서 문서에서 를 호출한다 */
  } /* savedReport의 처리 범위를 닫는다 */
  return { /* 보고서 문서 처리 결과를 호출부에 반환한다 */
    id: detail.id, /* ID 항목에 대응하는 값을 지정한다 */
    createdAt: Date.parse(detail.finished_at ?? detail.requested_at), /* 생성 시각 항목에 대응하는 값을 지정한다 */
    revision: detail.revision, /* 리비전 항목에 대응하는 값을 지정한다 */
    sources: (['unix', 'web', 'dbms'] as const).flatMap((id) => {
      const revision = detail.report?.source_revisions?.[id]
      return revision ? [{ name: 'CCE-' + id.toUpperCase(), revision }] : []
    }),
    scope, /* 범위를 관련 항목에 포함한다 */
    assets: [asset], /* assets 항목에 대응하는 값을 지정한다 */
    rows: detail.report.findings.filter(({ code }) => isKisaControl(code)).map((item) => reportRow(asset.id, item)),
  } /* savedReport의 처리 범위를 닫는다 */
} /* savedReport의 처리 범위를 닫는다 */

export const itemCode = (row: ReportRow) => row.code /* 보고서 문서에서 사용할 항목 코드 함수를 정의한다 */
export const itemCategory = (row: ReportRow) => row.guide?.category ?? '설정 점검' /* 보고서 문서에서 사용할 itemCategory 함수를 정의한다 */
export const itemSource = (row: ReportRow) => /* 보고서 문서에서 사용할 항목 원본 함수를 정의한다 */
  row.guide?.edition && row.guide.page ? `${row.guide.edition} KISA 상세가이드 p. ${row.guide.page}` : /* ‘상세가이드’ 문구를 보고서 문서에 포함한다 */
    row.guide ? '프로젝트 기준' : '—' /* ‘프로젝트 기준’ 문구를 보고서 문서에 포함한다 */
export function itemAssessment(row: ReportRow): Assessment | undefined { /* 행을 받아 보고서 문서의 itemAssessment 작업을 처리한다 */
  return row.assessment ?? (row.guide?.method === 'manual' ? 'manual' : row.status !== 'unknown' ? 'automatic' : undefined) /* 보고서 문서의 조건 충족 여부를 반환한다 */
} /* itemAssessment의 처리 범위를 닫는다 */
export function displayedVerdict(row: ReportRow): { label: string; tone: Tone } { /* 행을 받아 보고서 문서의 displayedVerdict 작업을 처리한다 */
  const method = itemAssessment(row) /* itemAssessment 호출 결과를 method 값으로 사용한다 */
  return row.status === 'unknown' && method && method !== 'automatic' /* 보고서 문서의 조건 충족 여부를 반환한다 */
    ? { label: assessmentLabels[method], tone: method === 'error' ? 'bad' : 'muted' } /* 보고서 문서 조건이 참일 때 사용할 값을 정한다 */
    : verdicts[row.status] /* 보고서 문서 조건이 거짓일 때 사용할 값을 정한다 */
} /* displayedVerdict의 처리 범위를 닫는다 */
export const isWeb16 = (row: ReportRow) => row.scope === 'Nginx' && row.code === 'WEB-16' /* 보고서 문서에서 사용할 isWeb16 함수를 정의한다 */
export function itemMethod(row: ReportRow) { /* 행을 받아 보고서 문서의 itemMethod 작업을 처리한다 */
  const method = itemAssessment(row) /* itemAssessment 호출 결과를 method 값으로 사용한다 */
  return method ? assessmentLabels[method] : '—' /* 보고서 문서 처리 결과를 호출부에 반환한다 */
} /* itemMethod의 처리 범위를 닫는다 */
export const itemAction = (row: ReportRow) => row.guide?.remediable ? '항목별 스크립트' : row.remedy ? '화면에서 조치' : row.guide ? '직접 조치' : '—' /* 보고서 문서에서 사용할 항목 작업 함수를 정의한다 */
export function itemRecheck(row: ReportRow) { /* 행을 받아 보고서 문서의 itemRecheck 작업을 처리한다 */
  if (!row.guide) return '—' /* row.guide 조건에 해당하면 여기서 결과를 반환한다 */
  return row.guide.method === 'manual' ? '조치 후 같은 점검 방법으로 확인하고 변경 근거를 기록합니다.' : '같은 범위를 재점검해 현재 설정과 판정을 확인합니다.' /* 보고서 문서의 조건 충족 여부를 반환한다 */
} /* itemRecheck의 처리 범위를 닫는다 */

function evidenceLabel(row: ReportRow) { /* 행을 받아 보고서 문서의 evidenceLabel 작업을 처리한다 */
  if (row.status === 'fail') return '취약 근거' /* row.status 조건에 해당하면 여기서 결과를 반환한다 */
  if (row.status === 'pass') return '판정 근거' /* row.status 조건에 해당하면 여기서 결과를 반환한다 */
  switch (itemAssessment(row)) { /* 보고서 문서 입력값에 따라 처리할 경우를 나눈다 */
    case 'not_applicable': return '제외 사유' /* 'not_applicable' 값에 해당하는 처리를 선택한다 */
    case 'error': return '점검 오류' /* 'error' 값에 해당하는 처리를 선택한다 */
    case 'manual': return '확인할 내용' /* 'manual' 값에 해당하는 처리를 선택한다 */
    default: return '미확인 사유' /* 기본 값에 표시할 문구를 연결한다 */
  } /* evidenceLabel의 처리 범위를 닫는다 */
} /* evidenceLabel의 처리 범위를 닫는다 */

function recordedText(value?: string) { /* 값을 받아 보고서 문서의 recordedText 작업을 처리한다 */
  return value?.trim() ? value : undefined /* 보고서 문서 처리 결과를 호출부에 반환한다 */
} /* recordedText의 처리 범위를 닫는다 */

export function findingSummary(row: ReportRow) { /* 행을 받아 보고서 문서의 findingSummary 작업을 처리한다 */
  const method = itemAssessment(row) /* itemAssessment 호출 결과를 method 값으로 사용한다 */
  const remedy = recordedText(row.guide?.remediation) ?? recordedText(row.guide?.fix?.description) /* recordedText 호출 결과를 remedy 값으로 사용한다 */
  const check = recordedText(row.guide?.check) ?? (method === 'manual' /* 검사 값을 결정할 조건을 비교한다 */
    ? '운영 기준과 현재 설정을 직접 대조하세요.' /* 보고서 문서 조건이 참일 때 사용할 값을 정한다 */
    : '같은 범위를 다시 점검해 이 항목의 판정을 확인하세요.') /* 보고서 문서 조건이 거짓일 때 사용할 값을 정한다 */
  return { /* 보고서 문서 처리 결과를 호출부에 반환한다 */
    label: evidenceLabel(row), /* 라벨 항목에 대응하는 값을 지정한다 */
    evidence: recordedText(row.evidence) ?? '저장된 점검 근거가 없습니다.', /* 판정 근거 값에 표시할 문구를 연결한다 */
    remedy: row.status === 'fail' ? remedy ?? '등록된 조치 방법이 없습니다.' : undefined, /* remedy 값에 표시할 문구를 연결한다 */
    check: row.status === 'unknown' && method === 'not_applicable' ? undefined : check, /* 검사 항목에 대응하는 값을 지정한다 */
  } /* findingSummary의 처리 범위를 닫는다 */
} /* findingSummary의 처리 범위를 닫는다 */

export function counts(rows: ReportRow[]) { /* 조회한 행을 받아 보고서 문서의 counts 작업을 처리한다 */
  const result = { pass: 0, fail: 0, unknown: 0, not_applicable: 0, total: rows.length } /* 항목 수를 읽어 결과 계산에 쓴다 */
  for (const row of rows) { /* 보고서 문서에서 행을 하나씩 처리한다 */
    result[itemAssessment(row) === 'not_applicable' ? 'not_applicable' : row.status] += 1 /* 보고서 문서 값과 기대값을 비교한다 */
  } /* counts의 처리 범위를 닫는다 */
  return result /* 결과를 호출부에 반환한다 */
} /* counts의 처리 범위를 닫는다 */

export function reportGroups(rows: ReportRow[]) { /* 조회한 행을 받아 보고서 문서의 reportGroups 작업을 처리한다 */
  const groups = new Map<string, { scope: string; category: string; rows: ReportRow[] }>() /* 그룹 목록 항목을 키별로 관리한다 */
  for (const row of rows) { /* 보고서 문서에서 행을 하나씩 처리한다 */
    const category = itemCategory(row) /* itemCategory 호출 결과를 category 값으로 사용한다 */
    const id = `${row.scope}/${category}` /* ID를 현재 값에 맞춰 구성한다 */
    const group = groups.get(id) ?? { scope: row.scope, category, rows: [] } /* get 호출 결과를 그룹 값으로 사용한다 */
    group.rows.push(row) /* group.rows에 항목을 추가한다 */
    groups.set(id, group) /* 그룹 목록을 저장한다 */
  } /* reportGroups의 처리 범위를 닫는다 */
  return [...groups.values()].map((group) => ({ ...group, ...counts(group.rows) })) /* 보고서 문서 처리 결과를 호출부에 반환한다 */
} /* reportGroups의 처리 범위를 닫는다 */

export function remedyCommand(row: ReportRow, apply = false) { /* 행, apply를 받아 보고서 문서의 remedyCommand 작업을 처리한다 */
  if (!row.guide?.remediable || !/^(?:(?:U|WEB|D)-\d{2}|linux\.auditd\.service)$/.test(row.code) || !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(row.assetId)) return /* row.guide 조건이 성립하지 않는 경우를 처리한다 */
  const revision = row.guide.fix_revision /* 보고서 문서의 리비전을 정한다 */
  if (!revision || !/^[0-9a-f]{40}$/.test(revision)) return /* 리비전 조건이 성립하지 않는 경우를 처리한다 */
  const command = `ansible-playbook -i deployment.json remediate-kisa.yml --limit '${row.assetId}' -e kisa_control=${row.code} -e kisa_cce_sha=${revision}` /* 명령을 현재 값에 맞춰 구성한다 */
  return apply ? `${command} -e kisa_apply=true` : command /* 보고서 문서 처리 결과를 호출부에 반환한다 */
} /* remedyCommand의 처리 범위를 닫는다 */
