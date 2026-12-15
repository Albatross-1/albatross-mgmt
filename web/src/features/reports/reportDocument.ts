import type { Assessment, AuditDetail, AuditRun, DbmsRole, Finding, Verdict } from '../audit/auditApi'
import type { Tone } from '../../components/visuals'

export const verdicts = {
  pass: { label: '양호', tone: 'good' },
  fail: { label: '취약', tone: 'bad' },
  unknown: { label: '미확인', tone: 'muted' },
} satisfies Record<Verdict, { label: string; tone: Tone }>

export const assessmentLabels = {
  automatic: '자동 판정',
  manual: '수동 확인',
  not_applicable: '해당 없음',
  error: '실행 오류',
} satisfies Record<Assessment, string>

export type ReportAsset = {
  id: string
  name: string
  platform: string
  address?: string | null
  services: string[]
  role?: DbmsRole | null
  instanceId?: string | null
}

export type ReportRow = Finding & { id: string; assetId: string }

export type ReportDocument = {
  id: string
  createdAt: number
  revision: string
  scope: string
  demo?: boolean
  assets: ReportAsset[]
  rows: ReportRow[]
}

// The API orders attempts newest first, including retries for the same server.
export function latestReportsByNode(runs: readonly AuditRun[]): AuditRun[] {
  const reports = new Map<string, AuditRun>()
  for (const run of runs) {
    if (run.state === 'succeeded' && !reports.has(run.node_id)) reports.set(run.node_id, run)
  }
  return [...reports.values()]
}

export function savedReport(detail: AuditDetail, scope: string, instanceId?: string | null): ReportDocument | undefined {
  if (!detail.report) return
  const asset: ReportAsset = {
    id: detail.node_id,
    name: detail.node_name,
    platform: detail.report.platform.label,
    address: detail.report.address,
    services: [...new Set(detail.report.services.map(({ name }) => name))],
    ...(detail.report.dbms_role ? { role: detail.report.dbms_role } : {}),
    ...(instanceId ? { instanceId } : {}),
  }
  return {
    id: detail.id,
    createdAt: Date.parse(detail.finished_at ?? detail.requested_at),
    revision: detail.revision,
    scope,
    assets: [asset],
    rows: detail.report.findings.map((item) => ({ ...item, id: `${asset.id}:${item.scope}:${item.code}`, assetId: asset.id })),
  }
}

export const itemCode = (row: ReportRow) => row.cce ?? row.code
export const itemCategory = (row: ReportRow) => row.guide?.category ?? '설정 점검'
export const itemSource = (row: ReportRow) =>
  row.guide?.edition && row.guide.page ? `${row.guide.edition} KISA 상세가이드 p. ${row.guide.page}` :
    row.guide ? '프로젝트 기준' : row.cce ? 'OpenSCAP · CCE' : '—'
export function itemAssessment(row: ReportRow): Assessment | undefined {
  return row.assessment ?? (row.guide?.method === 'manual' ? 'manual' : row.status !== 'unknown' ? 'automatic' : undefined)
}
export function displayedVerdict(row: ReportRow): { label: string; tone: Tone } {
  const method = itemAssessment(row)
  return row.status === 'unknown' && method && method !== 'automatic'
    ? { label: assessmentLabels[method], tone: method === 'error' ? 'bad' : 'muted' }
    : verdicts[row.status]
}
export const isWeb16 = (row: ReportRow) => row.scope === 'Nginx' && row.code === 'WEB-16'
export function itemMethod(row: ReportRow) {
  const method = itemAssessment(row)
  return method ? assessmentLabels[method] : '—'
}
export const itemAction = (row: ReportRow) => row.guide?.remediable ? '항목별 스크립트' : row.remedy ? '화면에서 조치' : row.guide ? '직접 조치' : '—'
export function itemRecheck(row: ReportRow) {
  if (!row.guide) return '—'
  return row.guide.method === 'manual' ? '조치 후 같은 점검 방법으로 확인하고 변경 근거를 기록합니다.' : '같은 범위를 재점검해 현재 설정과 판정을 확인합니다.'
}

function evidenceLabel(row: ReportRow) {
  if (row.status === 'fail') return '취약 근거'
  if (row.status === 'pass') return '판정 근거'
  switch (itemAssessment(row)) {
    case 'not_applicable': return '제외 사유'
    case 'error': return '점검 오류'
    case 'manual': return '확인할 내용'
    default: return '미확인 사유'
  }
}

function recordedText(value?: string) {
  return value?.trim() ? value : undefined
}

export function findingSummary(row: ReportRow) {
  const method = itemAssessment(row)
  const remedy = recordedText(row.guide?.remediation) ?? recordedText(row.guide?.fix?.description)
  const check = recordedText(row.guide?.check) ?? (method === 'manual'
    ? '운영 기준과 현재 설정을 직접 대조하세요.'
    : '같은 범위를 다시 점검해 이 항목의 판정을 확인하세요.')
  return {
    label: evidenceLabel(row),
    evidence: recordedText(row.evidence) ?? '저장된 점검 근거가 없습니다.',
    remedy: row.status === 'fail' ? remedy ?? '등록된 조치 방법이 없습니다.' : undefined,
    check: row.status === 'unknown' && method === 'not_applicable' ? undefined : check,
  }
}

export function counts(rows: ReportRow[]) {
  const result = { pass: 0, fail: 0, unknown: 0, not_applicable: 0, total: rows.length }
  for (const row of rows) {
    result[itemAssessment(row) === 'not_applicable' ? 'not_applicable' : row.status] += 1
  }
  return result
}

export function reportGroups(rows: ReportRow[]) {
  const groups = new Map<string, { scope: string; category: string; rows: ReportRow[] }>()
  for (const row of rows) {
    const category = itemCategory(row)
    const id = `${row.scope}/${category}`
    const group = groups.get(id) ?? { scope: row.scope, category, rows: [] }
    group.rows.push(row)
    groups.set(id, group)
  }
  return [...groups.values()].map((group) => ({ ...group, ...counts(group.rows) }))
}

export function remedyCommand(row: ReportRow, apply = false) {
  if (!row.guide?.remediable || !/^(?:(?:U|WEB|D)-\d{2}|linux\.auditd\.service)$/.test(row.code) || !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(row.assetId)) return
  const revision = row.guide.fix_revision
  if (!revision || !/^[0-9a-f]{40}$/.test(revision)) return
  const command = `ansible-playbook -i deployment.json remediate-kisa.yml --limit '${row.assetId}' -e kisa_control=${row.code} -e kisa_cce_sha=${revision}`
  return apply ? `${command} -e kisa_apply=true` : command
}
