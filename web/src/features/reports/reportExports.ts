import type { SheetData } from 'write-excel-file/universal'
import { counts, displayedVerdict, itemAction, itemCategory, itemCode, itemMethod, itemRecheck, itemSource, reportGroups } from './reportDocument'
import type { ReportDocument } from './reportDocument'
import { downloadFile, downloadHtml, escapeHtml } from './reportDownload'
import { formatDateTime } from '../../utils/time'

export function reportTable(headers: string[], rows: (string | number)[][]) {
  const content = rows.map((row) => `<tr>${row.map((value) => `<td>${escapeHtml(String(value))}</td>`).join('')}</tr>`).join('')
  return `<table><thead><tr>${headers.map((label) => `<th scope="col">${escapeHtml(label)}</th>`).join('')}</tr></thead><tbody>${content}</tbody></table>`
}

const assetHeaders = ['호스트명', '자산 ID', 'IP 주소', '운영체제', '발견한 서비스']
const summaryHeaders = ['범위', '분류', '전체', '양호', '취약', '미확인', '해당 없음']
const detailHeaders = [
  '호스트명', '범위', '분류', '항목 코드', '점검 항목', '중요도', '현재 판정', '점검 시각 (KST)',
  '현황 · 근거', '판정 방식', '점검 방법', '조치 방법', '재점검 방법', '조치 유형', '기준',
]

function assetRows(report: ReportDocument) {
  return report.assets.map((asset) => [asset.name, asset.id, asset.address ?? '—', asset.platform, asset.services.join(', ') || '—'])
}

function summaryRows(report: ReportDocument) {
  return reportGroups(report.rows).map((group) => [group.scope, group.category, group.total, group.pass, group.fail, group.unknown, group.not_applicable])
}

function detailRows(report: ReportDocument) {
  const names = new Map(report.assets.map((asset) => [asset.id, asset.name]))
  return report.rows.map((item) => [
    names.get(item.assetId) ?? item.assetId, item.scope, itemCategory(item), itemCode(item), item.title, item.guide?.severity ?? '—',
    displayedVerdict(item).label, item.checked_at ? formatDateTime(Date.parse(item.checked_at)) : '—', item.evidence,
    itemMethod(item), item.guide?.check ?? '—', item.guide?.remediation ?? '—', itemRecheck(item), itemAction(item), itemSource(item),
  ])
}

export function exportReportHtml(report: ReportDocument) {
  const title = '취약점 점검 상세 결과보고서'
  const time = formatDateTime(report.createdAt)
  downloadHtml(`${report.id}.html`, `<!doctype html>
<html lang="ko">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{font:15px/1.5 system-ui,sans-serif;color:#182c44;margin:28px}table{border-collapse:collapse;width:100%;margin-bottom:20px}
th,td{border:1px solid #d2deee;text-align:left;padding:7px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{background:#e7f0fd}
h1,h2{line-height:1.3}code{overflow-wrap:anywhere}.table{overflow:auto}.table table{min-width:1260px}</style></head>
<body><h1>${title}</h1><p>${report.demo ? '데모 · ' : ''}${escapeHtml(time)} KST · 최근 점검 범위 ${escapeHtml(report.scope)}</p>
<p>보고서 <code>${escapeHtml(report.id)}</code> · 점검 버전 <code>${escapeHtml(report.revision)}</code></p>
<h2>자산목록</h2>${reportTable(assetHeaders, assetRows(report))}
<h2>종합결과</h2>${reportTable(summaryHeaders, summaryRows(report))}
<h2>상세결과</h2><div class="table">${reportTable(detailHeaders, detailRows(report))}</div></body></html>`)
}

type CellValue = string | number | Date

export function reportSheet(sheet: string, rows: CellValue[][], widths: number[], stickyRowsCount = 1, stickyColumnsCount = 0) {
  const data: SheetData = rows.map((row, index) => {
    const header = index === 0
    const lineCounts = row.map((value, column) => {
      if (typeof value !== 'string') return 1
      return value.split('\n').reduce((sum, line) => {
        const display = line.replace(/[^\x00-\x7F]/g, 'aa').length
        return sum + Math.max(1, Math.ceil(display / (widths[column] - 2)))
      }, 0)
    })
    const height = header ? 24 : Math.min(255, 6 + Math.max(1, ...lineCounts) * 16)
    return row.map((value) => ({
      value,
      type: typeof value === 'string' ? String : typeof value === 'number' ? Number : Date,
      format: value instanceof Date ? 'yyyy-mm-dd hh:mm' : undefined,
      height,
      wrap: true,
      alignVertical: 'center',
      align: header ? 'center' : undefined,
      textColor: header ? '#FFFFFF' : '#182C44',
      backgroundColor: header ? '#244F89' : index % 2 === 1 ? '#F3F7FC' : undefined,
      fontWeight: header || row[0] === '합계' ? 'bold' : undefined,
    }))
  })
  return { sheet, data, columns: widths.map((width) => ({ width })), showGridLines: false, stickyRowsCount, stickyColumnsCount }
}

export async function exportReportXlsx(report: ReportDocument) {
  const { default: writeExcel } = await import('write-excel-file/universal')
  const KST_OFFSET = 9 * 60 * 60 * 1000
  const totals = counts(report.rows)
  const cover = reportSheet('표지', [
    ['취약점 점검 상세 결과보고서', 'Albatross'],
    ['보고서 ID', report.id],
    ['점검일시 (KST)', new Date(report.createdAt + KST_OFFSET)],
    ['최근 점검 범위', report.scope],
    ['점검 버전', report.revision],
    ['환경', report.demo ? '데모' : '운영'],
    ['자산 수', report.assets.length],
    ['전체 항목', totals.total],
    ['양호', totals.pass],
    ['취약', totals.fail],
    ['미확인', totals.unknown],
    ['해당 없음', totals.not_applicable],
  ], [34, 60], 0)
  const unique = new Map(report.rows.map((row) => [`${row.scope}:${itemCode(row)}`, row]))
  const criteriaRows = [...unique.values()].map((row) => [
    row.scope, itemCategory(row), itemCode(row), row.title, row.guide?.severity ?? '—',
    row.guide?.check ?? '—', itemMethod(row), itemSource(row),
  ])
  const sheets = [
    cover,
    reportSheet('자산목록', [assetHeaders, ...assetRows(report)], [27, 30, 18, 24, 50]),
    reportSheet('점검항목', [
      ['범위', '분류', '항목 코드', '점검 항목', '중요도', '점검 방법', '확인 방식', '기준'], ...criteriaRows,
    ], [24, 23, 23, 38, 11, 58, 16, 32]),
    reportSheet('종합결과', [
      summaryHeaders, ...summaryRows(report), ['합계', '', totals.total, totals.pass, totals.fail, totals.unknown, totals.not_applicable],
    ], [26, 26, 12, 12, 12, 12, 14]),
    reportSheet('상세결과', [detailHeaders, ...detailRows(report)], [26, 24, 24, 18, 38, 11, 15, 29, 50, 15, 61, 61, 46, 22, 32], 1, 1),
  ]
  const file = await writeExcel(sheets, { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob()
  downloadFile(`${report.id}.xlsx`, file)
}
