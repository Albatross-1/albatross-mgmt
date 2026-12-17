import { escapeHtml } from '../reports/reportDownload'
import { reportSheet, reportTable } from '../reports/reportExports'
import { type recoveryReport } from './recoveryReport'

type Report = Pick<ReturnType<typeof recoveryReport>, 'details' | 'rows' | 'headers' | 'name' | 'duration' | 'elapsed' | 'observedLabel'> & { note?: string; maintenance?: boolean }
export const timeNote = '처리 시간은 접수부터 결과 기록까지입니다. 관측부터 정상 확인까지는 접수 전 대기도 포함합니다. 실제 서비스 중단 시각은 다를 수 있습니다.'

export function recoveryHtml(report: Report) {
  const { details, rows, headers, name, duration, elapsed, observedLabel } = report
  const info = Object.fromEntries(details)
  const title = report.maintenance ? '부하 점검 보고서' : '장애 복구 보고서'
  const text = (key: string) => escapeHtml(String(info[key]))
  const tone = info['상태'] === '정상 확인' ? 'ok' : info['상태'] === '실패' ? 'bad' : ''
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
  <footer>${escapeHtml(report.note ?? timeNote)}</footer></main></body></html>`
}

export async function recoveryWorkbook(report: Report) {
  const { default: writeExcel } = await import('write-excel-file/universal')
  const { details, headers, rows } = report
  const info = Object.fromEntries(details)
  const overview = reportSheet('작업 개요', [['Albatross', report.maintenance ? '부하 점검 보고서' : '장애 복구 보고서'], ...details, ['시간 기준', report.note ?? timeNote]], [36, 70])
  const events = reportSheet('이벤트 기록', [headers, ...rows], [24, 30, 24, 56])
  function emphasize(row: typeof overview.data[number], ok = false) {
    for (const cell of row) {
      if (!cell || typeof cell !== 'object') continue
      Object.assign(cell, { fontWeight: 'bold', backgroundColor: ok ? '#E0F4EC' : '#E6EFFC',
        textColor: ok ? '#096747' : '#1F4C87' })
    }
  }
  details.forEach(([key], i) => {
    if (key === '상태' || key === '작업 결과') emphasize(overview.data[i + 1], info['상태'] === '정상 확인')
    if (key === '처리 시간 (초)' || key === '관측부터 정상 확인까지 (초)') emphasize(overview.data[i + 1])
  })
  emphasize(events.data[events.data.length - 1], info['상태'] === '정상 확인')
  const workbook = await writeExcel([overview, events], { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob()
  // The pinned writer omits the named Normal style. Only process this small, locally generated report.
  const { unzipSync, zipSync, strFromU8, strToU8 } = await import('fflate')
  const parts = unzipSync(new Uint8Array(await workbook.arrayBuffer()))
  const path = 'xl/styles.xml'
  const styles = strFromU8(parts[path])
  if (styles.includes('<cellStyles') || styles.includes('<cellStyleXfs') || !styles.includes('<cellXfs ')) return workbook
  parts[path] = strToU8(styles
    .replace('<cellXfs ', '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs ')
    .replace('</cellXfs>', '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'))
  return new Blob([new Uint8Array(zipSync(parts))], { type: workbook.type })
}
