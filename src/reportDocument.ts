import type { AuditDetail, Finding, Verdict } from './auditApi'
import type { Tone } from './visuals'

export const verdicts = {
  pass: { label: '양호', tone: 'good' },
  fail: { label: '취약', tone: 'bad' },
  unknown: { label: '미확인', tone: 'muted' },
} satisfies Record<Verdict, { label: string; tone: Tone }>

export type ReportAsset = {
  id: string
  name: string
  platform: string
  address?: string | null
  services: string[]
}

export type ReportRow = Finding & { id: string; assetId: string; previous?: Verdict }

export type ReportDocument = {
  id: string
  createdAt: number
  revision: string
  scope: string
  demo?: boolean
  previousId?: string | null
  assets: ReportAsset[]
  rows: ReportRow[]
}

export function savedReport(detail: AuditDetail, scope: string): ReportDocument | undefined {
  if (!detail.report) return
  const previous = new Map(detail.previous_findings.map((item) => [item.code, item]))
  const asset = {
    id: detail.node_id,
    name: detail.node_name,
    platform: detail.report.platform.label,
    address: detail.report.address,
    services: [...new Set(detail.report.services.map(({ name }) => name))],
  }
  const rows: ReportRow[] = detail.report.findings.map((item) => {
    const prior = previous.get(item.code)
    previous.delete(item.code)
    return { ...item, id: `${asset.id}:${item.code}`, assetId: asset.id, previous: prior?.status }
  })
  for (const item of previous.values()) {
    rows.push({
      ...item, id: `${asset.id}:${item.code}`, assetId: asset.id, previous: item.status, status: 'unknown',
      evidence: '이번 점검에서 이 항목의 결과를 수집하지 못했습니다.',
    })
  }
  return {
    id: detail.id,
    createdAt: Date.parse(detail.finished_at ?? detail.requested_at),
    revision: detail.revision,
    scope,
    previousId: detail.previous_id,
    assets: [asset],
    rows,
  }
}

export const itemCode = (row: ReportRow) => row.cce ?? row.code
export const itemCategory = (row: ReportRow) => row.guide?.category ?? '설정 점검'
export const itemSource = (row: ReportRow) =>
  row.guide?.edition && row.guide.page ? `${row.guide.edition} KISA 상세가이드 p. ${row.guide.page}` :
    row.guide ? '프로젝트 기준' : row.cce ? 'OpenSCAP · CCE' : '—'
export const itemMethod = (row: ReportRow) =>
  row.guide?.method === 'manual' ? '수동 확인' : row.guide ? '설정 수집' : '—'
export const itemAction = (row: ReportRow) => row.guide?.script ? '항목별 스크립트' : row.remedy ? '화면에서 조치' : row.guide ? '직접 조치' : '—'
export function itemRecheck(row: ReportRow) {
  if (!row.guide) return '—'
  return row.guide.method === 'manual' ? '조치 후 같은 점검 방법으로 확인하고 변경 근거를 기록합니다.' : '같은 범위를 재점검해 현재 설정과 판정을 확인합니다.'
}

export function counts(rows: ReportRow[]) {
  const result = { pass: 0, fail: 0, unknown: 0, improved: 0, total: rows.length }
  for (const row of rows) {
    result[row.status] += 1
    if (row.previous === 'fail' && row.status === 'pass') result.improved += 1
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
  if (!row.guide?.script || !/^(U|WEB|D)-\d{2}$/.test(row.code) || !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(row.assetId)) return
  const command = `ansible-playbook -i deployment.json remediate-kisa.yml --limit '${row.assetId}' -e kisa_control=${row.code}`
  return apply ? `${command} -e kisa_apply=true` : command
}
