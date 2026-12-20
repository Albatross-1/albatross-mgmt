import type { SheetData } from 'write-excel-file/universal' /* universal에서 타입 정보만 가져온다 */
import { counts, displayedVerdict, itemAction, itemCategory, itemCode, itemMethod, itemRecheck, itemSource, reportGroups } from './reportDocument' /* 보고서 내보내기에 필요한 reportDocument 모듈을 불러온다 */
import type { ReportDocument } from './reportDocument' /* reportDocument에서 타입 정보만 가져온다 */
import { downloadFile, downloadHtml, escapeHtml } from './reportDownload' /* 보고서 내보내기에 필요한 reportDownload 모듈을 불러온다 */
import { formatDateTime } from '../../utils/time' /* 보고서 내보내기에 필요한 time 모듈을 불러온다 */

export function reportTable(headers: string[], rows: (string | number)[][]) { /* 헤더, 조회한 행을 받아 보고서 내보내기의 reportTable 작업을 처리한다 */
  const content = rows.map((row) => `<tr>${row.map((value) => `<td>${escapeHtml(String(value))}</td>`).join('')}</tr>`).join('') /* 각 항목을 변환해 내용을 만든다 */
  return `<table><thead><tr>${headers.map((label) => `<th scope="col">${escapeHtml(label)}</th>`).join('')}</tr></thead><tbody>${content}</tbody></table>` /* 보고서 내보내기 처리 결과를 호출부에 반환한다 */
} /* reportTable의 처리 범위를 닫는다 */

const assetHeaders = ['호스트명', '자산 ID', 'IP 주소', '운영체제', '발견한 서비스'] /* 보고서 내보내기의 assetHeaders을 정한다 */
const summaryHeaders = ['범위', '분류', '전체', '양호', '취약', '미확인', '해당 없음'] /* 보고서 내보내기의 요약 헤더를 정한다 */
const detailHeaders = [ /* 보고서 내보내기의 상세 정보 헤더를 정한다 */
  '호스트명', '범위', '분류', '항목 코드', '점검 항목', '중요도', '현재 판정', '점검 시각 (KST)', /* ‘호스트명’ 문구를 보고서 내보내기에 포함한다 */
  '현황 · 근거', '판정 방식', '점검 방법', '조치 방법', '재점검 방법', '조치 유형', '기준', /* ‘현황 · 근거’ 문구를 보고서 내보내기에 포함한다 */
] /* 보고서 내보내기의 값 구성을 마친다 */

function assetRows(report: ReportDocument) { /* 보고서를 받아 보고서 내보내기의 assetRows 작업을 처리한다 */
  return report.assets.map((asset) => [asset.name, asset.id, asset.address ?? '—', asset.platform, asset.services.join(', ') || '—']) /* map 호출 결과를 반환한다 */
} /* assetRows의 처리 범위를 닫는다 */

function summaryRows(report: ReportDocument) { /* 보고서를 받아 보고서 내보내기의 summaryRows 작업을 처리한다 */
  return reportGroups(report.rows).map((group) => [group.scope, group.category, group.total, group.pass, group.fail, group.unknown, group.not_applicable]) /* reportGroups 호출 결과를 반환한다 */
} /* summaryRows의 처리 범위를 닫는다 */

function detailRows(report: ReportDocument) { /* 보고서를 받아 보고서 내보내기의 detailRows 작업을 처리한다 */
  const names = new Map(report.assets.map((asset) => [asset.id, asset.name])) /* 이름 목록 항목을 키별로 관리한다 */
  return report.rows.map((item) => [ /* map 호출 결과를 반환한다 */
    names.get(item.assetId) ?? item.assetId, item.scope, itemCategory(item), itemCode(item), item.title, item.guide?.severity ?? '—', /* 보고서 내보내기에서 get을 호출한다 */
    displayedVerdict(item).label, item.checked_at ? formatDateTime(Date.parse(item.checked_at)) : '—', item.evidence, /* 보고서 내보내기에서 displayedVerdict을 호출한다 */
    itemMethod(item), item.guide?.check ?? '—', item.guide?.remediation ?? '—', itemRecheck(item), itemAction(item), itemSource(item), /* 보고서 내보내기에서 itemMethod를 호출한다 */
  ]) /* detailRows의 값 구성을 마친다 */
} /* detailRows의 처리 범위를 닫는다 */

export function exportReportHtml(report: ReportDocument) { /* 보고서 내보내기에서 보고서 HTML을 내보낸다 */
  const title = '취약점 점검 상세 결과보고서' /* 보고서 내보내기의 제목을 정한다 */
  const time = formatDateTime(report.createdAt) /* formatDateTime 호출 결과를 시각 값으로 사용한다 */
  downloadHtml(`${report.id}.html`, `<!doctype html>
<html lang="ko">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{font:15px/1.5 system-ui,sans-serif;color:#182c44;margin:28px}table{border-collapse:collapse;width:100%;margin-bottom:20px}
th,td{border:1px solid #d2deee;text-align:left;padding:7px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{background:#e7f0fd}
h1,h2{line-height:1.3}code{overflow-wrap:anywhere}.table{overflow:auto}.table table{min-width:1260px}</style></head>
<body><h1>${title}</h1><p>${report.demo ? '데모 · ' : ''}${escapeHtml(time)} KST · 최근 점검 범위 ${escapeHtml(report.scope)}</p>
<p>보고서 <code>${escapeHtml(report.id)}</code> · 점검 버전 <code>${escapeHtml(report.revision)}</code></p>
${(report.sources ?? []).map(({ name, revision }) => '<p>' + escapeHtml(name) + ' <code>' + escapeHtml(revision) + '</code></p>').join('')}
<h2>자산목록</h2>${reportTable(assetHeaders, assetRows(report))}
<h2>종합결과</h2>${reportTable(summaryHeaders, summaryRows(report))}
<h2>상세결과</h2><div class="table">${reportTable(detailHeaders, detailRows(report))}</div></body></html>`) /* 1행 보고서, ID, HTML을 보고서 내보내기 본문에 포함한다 · 2행 보고서 내보내기 html을 배치한다 · 3행 보고서 내보내기 head를 배치한다 · 4행 보고서 내보내기 style를 배치한다 · 5행 문자열, 왼쪽, 위쪽을 보고서 내보내기 본문에 포함한다 · 6행 한 줄, 높이, 코드를 보고서 내보내기 본문에 포함한다 · 7행 보고서 내보내기 body를 배치한다 · 8행 ‘보고서’ 문단을 표시한다 · 9행 ‘자산목록’ 구역 제목을 표시한다 · 10행 ‘종합결과’ 구역 제목을 표시한다 · ‘상세결과’ 구역 제목을 표시한다 */
} /* exportReportHtml의 처리 범위를 닫는다 */

type CellValue = string | number | Date /* 보고서 내보내기에서 사용할 CellValue 타입을 정의한다 */

export function reportSheet(sheet: string, rows: CellValue[][], widths: number[], stickyRowsCount = 1, stickyColumnsCount = 0) { /* sheet, 조회한 행을 받아 보고서 내보내기의 reportSheet 작업을 처리한다 */
  const data: SheetData = rows.map((row, index) => { /* 각 항목을 변환해 데이터를 만든다 */
    const header = index === 0 /* 헤더 값을 결정할 조건을 비교한다 */
    const lineCounts = row.map((value, column) => { /* 각 항목을 변환해 한 줄 집계를 만든다 */
      if (typeof value !== 'string') return 1 /* 보고서 내보내기에서 값의 자료형이 맞는지 확인한다 */
      return value.split('\n').reduce((sum, line) => { /* split 호출 결과를 반환한다 */
        const display = line.replace(/[^\x00-\x7F]/g, 'aa').length /* 항목 수를 읽어 표시 계산에 쓴다 */
        return sum + Math.max(1, Math.ceil(display / (widths[column] - 2))) /* 보고서 내보내기 처리 결과를 호출부에 반환한다 */
      }, 0) /* reportSheet의 처리 단계를 마친다 */
    }) /* reportSheet의 처리 범위를 닫는다 */
    const height = header ? 24 : Math.min(255, 6 + Math.max(1, ...lineCounts) * 16) /* 조건에 맞춰 높이를 선택한다 */
    return row.map((value) => ({ /* map 호출 결과를 반환한다 */
      value, /* 값을 관련 항목에 포함한다 */
      type: typeof value === 'string' ? String : typeof value === 'number' ? Number : Date, /* 자료형 항목에 대응하는 값을 지정한다 */
      format: value instanceof Date ? 'yyyy-mm-dd hh:mm' : undefined, /* format 항목에 대응하는 값을 지정한다 */
      height, /* 높이를 관련 항목에 포함한다 */
      wrap: true, /* wrap 항목에 대응하는 값을 지정한다 */
      alignVertical: 'center', /* alignVertical 항목에 대응하는 값을 지정한다 */
      align: header ? 'center' : undefined, /* align 항목에 대응하는 값을 지정한다 */
      textColor: header ? '#FFFFFF' : '#182C44', /* 문자열 색상 항목에 대응하는 값을 지정한다 */
      backgroundColor: header ? '#244F89' : index % 2 === 1 ? '#F3F7FC' : undefined, /* backgroundColor 항목에 대응하는 값을 지정한다 */
      fontWeight: header || row[0] === '합계' ? 'bold' : undefined, /* fontWeight 값에 표시할 문구를 연결한다 */
    })) /* reportSheet의 처리 범위를 닫는다 */
  }) /* reportSheet의 처리 범위를 닫는다 */
  return { sheet, data, columns: widths.map((width) => ({ width })), showGridLines: false, stickyRowsCount, stickyColumnsCount } /* 보고서 내보내기 처리 결과를 호출부에 반환한다 */
} /* reportSheet의 처리 범위를 닫는다 */

export async function exportReportXlsx(report: ReportDocument) { /* 보고서 내보내기에서 report_xlsx을 내보낸다 */
  const { default: writeExcel } = await import('write-excel-file/universal') /* 비동기 작업을 마친 뒤 default: writeExcel을 받는다 */
  const KST_OFFSET = 9 * 60 * 60 * 1000 /* 보고서 내보내기의 KST_OFFSET을 정한다 */
  const totals = counts(report.rows) /* counts 호출 결과를 totals 값으로 사용한다 */
  const cover = reportSheet('표지', [ /* reportSheet 호출 결과를 cover 값으로 사용한다 */
    ['취약점 점검 상세 결과보고서', 'Albatross'], /* ‘취약점 점검 상세 결과보고서’ 문구를 보고서 내보내기에 포함한다 */
    ['보고서 ID', report.id], /* ‘보고서’ 문구를 보고서 내보내기에 포함한다 */
    ['점검일시 (KST)', new Date(report.createdAt + KST_OFFSET)], /* 신규를 저장할 열을 정의한다 */
    ['최근 점검 범위', report.scope], /* ‘최근 점검 범위’ 문구를 보고서 내보내기에 포함한다 */
    ['점검 버전', report.revision], /* ‘점검 버전’ 문구를 보고서 내보내기에 포함한다 */
    ...(report.sources ?? []).map(({ name, revision }) => [name, revision]),
    ['환경', report.demo ? '데모' : '운영'], /* ‘환경’ 문구를 보고서 내보내기에 포함한다 */
    ['자산 수', report.assets.length], /* ‘자산 수’ 문구를 보고서 내보내기에 포함한다 */
    ['전체 항목', totals.total], /* ‘전체 항목’ 문구를 보고서 내보내기에 포함한다 */
    ['양호', totals.pass], /* ‘양호’ 문구를 보고서 내보내기에 포함한다 */
    ['취약', totals.fail], /* ‘취약’ 문구를 보고서 내보내기에 포함한다 */
    ['미확인', totals.unknown], /* ‘미확인’ 문구를 보고서 내보내기에 포함한다 */
    ['해당 없음', totals.not_applicable], /* ‘해당 없음’ 문구를 보고서 내보내기에 포함한다 */
  ], [34, 60], 0) /* exportReportXlsx 처리에 필요한 값을 이어서 지정한다 */
  const unique = new Map(report.rows.map((row) => [`${row.scope}:${itemCode(row)}`, row])) /* unique 항목을 키별로 관리한다 */
  const criteriaRows = [...unique.values()].map((row) => [ /* 각 항목을 변환해 criteriaRows을 만든다 */
    row.scope, itemCategory(row), itemCode(row), row.title, row.guide?.severity ?? '—', /* 행을 exportReportXlsx 처리에 사용한다 */
    row.guide?.check ?? '—', itemMethod(row), itemSource(row), /* 행을 exportReportXlsx 처리에 사용한다 */
  ]) /* exportReportXlsx의 값 구성을 마친다 */
  const sheets = [ /* 보고서 내보내기의 sheets을 정한다 */
    cover, /* cover을 관련 항목에 포함한다 */
    reportSheet('자산목록', [assetHeaders, ...assetRows(report)], [27, 30, 18, 24, 50]), /* 보고서 내보내기에서 reportSheet을 호출한다 */
    reportSheet('점검항목', [ /* 보고서 내보내기에서 reportSheet을 호출한다 */
      ['범위', '분류', '항목 코드', '점검 항목', '중요도', '점검 방법', '확인 방식', '기준'], ...criteriaRows, /* ‘범위’ 문구를 보고서 내보내기에 포함한다 */
    ], [24, 23, 23, 38, 11, 58, 16, 32]), /* exportReportXlsx 처리에 필요한 값을 이어서 지정한다 */
    reportSheet('종합결과', [ /* 보고서 내보내기에서 reportSheet을 호출한다 */
      summaryHeaders, ...summaryRows(report), ['합계', '', totals.total, totals.pass, totals.fail, totals.unknown, totals.not_applicable], /* 요약 헤더를 관련 항목에 포함한다 */
    ], [26, 26, 12, 12, 12, 12, 14]), /* exportReportXlsx 처리에 필요한 값을 이어서 지정한다 */
    reportSheet('상세결과', [detailHeaders, ...detailRows(report)], [26, 24, 24, 18, 38, 11, 15, 29, 50, 15, 61, 61, 46, 22, 32], 1, 1), /* 보고서 내보내기에서 reportSheet을 호출한다 */
  ] /* exportReportXlsx의 값 구성을 마친다 */
  const file = await writeExcel(sheets, { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob() /* 비동기 작업을 마친 뒤 파일을 받는다 */
  downloadFile(`${report.id}.xlsx`, file) /* 보고서 내보내기에서 downloadFile를 호출한다 */
} /* exportReportXlsx의 처리 범위를 닫는다 */
