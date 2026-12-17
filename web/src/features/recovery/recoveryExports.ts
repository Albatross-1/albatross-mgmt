import { escapeHtml } from '../reports/reportDownload' /* 복구 보고서 저장에 필요한 reportDownload 모듈을 불러온다 */
import { reportSheet, reportTable } from '../reports/reportExports' /* 복구 보고서 저장에 필요한 reportExports 모듈을 불러온다 */
import { type recoveryReport } from './recoveryReport' /* 복구 보고서 저장에 필요한 recoveryReport 모듈을 불러온다 */

type Report = Pick<ReturnType<typeof recoveryReport>, 'details' | 'rows' | 'headers' | 'name' | 'duration' | 'elapsed' | 'observedLabel'> & { note?: string; maintenance?: boolean } /* 복구 보고서 저장에서 사용할 Report 타입을 정의한다 */
export const timeNote = '처리 시간은 접수부터 결과 기록까지입니다. 관측부터 정상 확인까지는 접수 전 대기도 포함합니다. 실제 서비스 중단 시각은 다를 수 있습니다.' /* 복구 보고서 저장의 timeNote를 정한다 */

export function recoveryHtml(report: Report) { /* 보고서를 받아 복구 보고서 저장의 recoveryHtml 작업을 처리한다 */
  const { details, rows, headers, name, duration, elapsed, observedLabel } = report /* 복구 보고서 저장의 상세 내역을 정한다 */
  const info = Object.fromEntries(details) /* fromEntries 호출 결과를 정보 값으로 사용한다 */
  const title = report.maintenance ? '부하 점검 보고서' : '장애 복구 보고서' /* 조건에 맞춰 제목을 선택한다 */
  const text = (key: string) => escapeHtml(String(info[key])) /* 복구 보고서 저장에서 사용할 문자열 함수를 정의한다 */
  const tone = info['상태'] === '정상 확인' ? 'ok' : info['상태'] === '실패' ? 'bad' : '' /* 상태 색상 값을 결정할 조건을 비교한다 */
  return `<!doctype html><html lang="ko"><head><meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1"><title>Albatross · ${escapeHtml(name)} ${title}</title>
  <style>
  *{box-sizing:border-box}body{color:#182f4a;background:#eff4fa;font:15px/1.55 system-ui;margin:0}
  main{margin:26px auto;max-width:1000px;padding:0 18px}header{background:#214b81;color:white;padding:24px;border-radius:14px}
  h1{font-size:25px;margin:6px 0;overflow-wrap:anywhere}h2{font-size:17px;margin:0 0 12px}
  section,article{background:white;border:1px solid #cedbeb;border-radius:12px;padding:18px;margin-top:15px}
  aside{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:10px}
  strong{display:block;font-size:23px}small,footer{color:#4d6380}.ok{color:#086449}.bad{color:#a12d41}
  table{border-collapse:collapse;width:100%}td,th{padding:8px 12px;text-align:left;border-bottom:1px solid #e2ebf4;overflow-wrap:anywhere}
  th{background:#edf3fb;color:#234d7e}section:first-of-type td:first-child{width:32%;color:#456285}
  tr{break-inside:avoid}footer{margin:16px 0;font-size:13px}
  @media(max-width:520px){main{padding:6px;margin:0}section{padding:8px}td,th{padding:6px;font-size:12px}aside{gap:0}}
  @media print{body{background:white;font-size:10px}main{margin:0}header{background:white;color:#214b81;padding:0}
  section,article{margin-top:8px;padding:10px}td,th{padding:4px}h1,strong{font-size:17px}footer{font-size:10px}}
  </style></head><body><main><header>Albatross · ${title}
  <h1>${escapeHtml(name)} · ${text('실행 방식')} · ${text('작업')}</h1>${text('스택')} / ${text('대상 EC2')}</header>
  <aside><article><small>작업 상태</small><strong class="${tone}">${text('상태')}</strong></article>
  <article><small>접수부터 결과까지</small><strong>${escapeHtml(duration)}</strong></article>
  <article><small>${escapeHtml(observedLabel)}${report.maintenance ? '' : '부터 정상 확인까지'}</small><strong>${escapeHtml(elapsed)}</strong></article></aside>
  <section><h2>작업 개요</h2>${reportTable(['항목', '값'], details)}</section>
  <section><h2>${report.maintenance ? '점검 기록' : '복구 과정'} · 한국 시간</h2>${reportTable(headers, rows)}</section>
  <footer>${escapeHtml(report.note ?? timeNote)}</footer></main></body></html>` /* 1행 HTML을 복구 보고서 저장 본문에 포함한다 · 2행 복구 보고서 저장 meta를 배치한다 · 3행 복구 보고서 저장 style를 배치한다 · 4행 본문, 색상, 화면을 복구 보고서 저장 본문에 포함한다 · 5행 자동, 최대, 너비를 복구 보고서 저장 본문에 포함한다 · 6행 크기를 복구 보고서 저장 본문에 포함한다 · 7행 구역, 위쪽을 복구 보고서 저장 본문에 포함한다 · 8행 표시, 템플릿, 열 목록을 복구 보고서 저장 본문에 포함한다 · 9행 표시, 크기, 색상을 복구 보고서 저장 본문에 포함한다 · 10행 표, 너비, 문자열을 복구 보고서 저장 본문에 포함한다 · 11행 색상, 구역, 첫을 복구 보고서 저장 본문에 포함한다 · 12행 크기를 복구 보고서 저장 본문에 포함한다 · 13행 최대, 너비, 구역을 복구 보고서 저장 본문에 포함한다 · 14행 본문, 크기, 헤더를 복구 보고서 저장 본문에 포함한다 · 15행 구역, 위쪽, 크기를 복구 보고서 저장 본문에 포함한다 · 16행 복구 보고서 저장 style를 닫는다 · 17행 복구 보고서 저장 화면 제목을 배치한다 · 18행 ‘작업 상태’ 보조 영역을 표시한다 · 19행 ‘접수부터 결과까지’ 항목을 표시한다 · 20행 복구 보고서 저장 항목을 배치한다 · 21행 ‘작업 개요’ 구역을 표시한다 · 22행 복구 보고서 저장 구역을 배치한다 · 복구 보고서 저장 바닥글을 배치한다 */
} /* recoveryHtml의 처리 범위를 닫는다 */

export async function recoveryWorkbook(report: Report) { /* 보고서를 받아 복구 보고서 저장의 recoveryWorkbook 작업을 처리한다 */
  const { default: writeExcel } = await import('write-excel-file/universal') /* 비동기 작업을 마친 뒤 default: writeExcel을 받는다 */
  const { details, headers, rows } = report /* 복구 보고서 저장의 상세 내역을 정한다 */
  const info = Object.fromEntries(details) /* fromEntries 호출 결과를 정보 값으로 사용한다 */
  const overview = reportSheet('작업 개요', [['Albatross', report.maintenance ? '부하 점검 보고서' : '장애 복구 보고서'], ...details, ['시간 기준', report.note ?? timeNote]], [36, 70]) /* 조건에 맞춰 overview를 선택한다 */
  const events = reportSheet('이벤트 기록', [headers, ...rows], [24, 30, 24, 56]) /* reportSheet 호출 결과를 이벤트 목록 값으로 사용한다 */
  function emphasize(row: typeof overview.data[number], ok = false) { /* 행, ok을 받아 복구 보고서 저장의 emphasize 작업을 처리한다 */
    for (const cell of row) { /* 복구 보고서 저장에서 cell을 하나씩 처리한다 */
      if (!cell || typeof cell !== 'object') continue /* 복구 보고서 저장 값의 자료형을 검사한다 */
      Object.assign(cell, { fontWeight: 'bold', backgroundColor: ok ? '#E0F4EC' : '#E6EFFC', /* 복구 보고서 저장에서 assign을 호출한다 */
        textColor: ok ? '#096747' : '#1F4C87' }) /* 문자열 색상 항목에 대응하는 값을 지정한다 */
    } /* emphasize의 처리 범위를 닫는다 */
  } /* emphasize의 처리 범위를 닫는다 */
  details.forEach(([key], i) => { /* 복구 보고서 저장에서 forEach을 호출한다 */
    if (key === '상태' || key === '작업 결과') emphasize(overview.data[i + 1], info['상태'] === '정상 확인') /* 키 값이 비교 기준과 일치하는지 확인한다 */
    if (key === '처리 시간 (초)' || key === '관측부터 정상 확인까지 (초)') emphasize(overview.data[i + 1]) /* 키 값이 비교 기준과 일치하는지 확인한다 */
  }) /* recoveryWorkbook의 처리 범위를 닫는다 */
  emphasize(events.data[events.data.length - 1], info['상태'] === '정상 확인') /* 복구 보고서 저장에서 emphasize를 호출한다 */
  const workbook = await writeExcel([overview, events], { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob() /* 비동기 작업을 마친 뒤 workbook을 받는다 */
  // The pinned writer omits the named Normal style. Only process this small, locally generated report.
  const { unzipSync, zipSync, strFromU8, strToU8 } = await import('fflate') /* 비동기 작업을 마친 뒤 unzipSync를 받는다 */
  const parts = unzipSync(new Uint8Array(await workbook.arrayBuffer())) /* 비동기 작업을 마친 뒤 parts을 받는다 */
  const path = 'xl/styles.xml' /* 복구 보고서 저장의 경로를 정한다 */
  const styles = strFromU8(parts[path]) /* strFromU8 호출 결과를 styles 값으로 사용한다 */
  if (styles.includes('<cellStyles') || styles.includes('<cellStyleXfs') || !styles.includes('<cellXfs ')) return workbook /* styles.includes 조건에 해당하면 여기서 결과를 반환한다 */
  parts[path] = strToU8(styles /* parts에 키별 값을 기록한다 */
    .replace('<cellXfs ', '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs ') /* 복구 보고서 저장에서 replace를 호출한다 */
    .replace('</cellXfs>', '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>')) /* 복구 보고서 저장에서 replace를 호출한다 */
  return new Blob([new Uint8Array(zipSync(parts))], { type: workbook.type }) /* 복구 보고서 저장 처리 결과를 호출부에 반환한다 */
} /* recoveryWorkbook의 처리 범위를 닫는다 */
