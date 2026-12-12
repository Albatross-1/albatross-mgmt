import { cceUnavailable, duration, eventDurations, incidentDate, incidentStages, incidentState, objectiveStatus } from './incidentData'
import type { IncidentDetail } from './incidentData'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { reportSheet, reportTable } from '../reports/reportExports'

export const incidentEventHeaders = ['단계', '시각 (KST)', '소요', '출처', '대상', '근거']
const title = '통합 사고 보고서'

function reportSections(detail: IncidentDetail) {
  const { incident, events, cce } = detail
  const measuredFrom = incident.outage_at ? '장애 발생 기준' : 'EC2 중지·종료 감지 기준'
  const rto = objectiveStatus(incident.recovery_seconds, incident.target_rto_seconds)
  const rpo = objectiveStatus(incident.estimated_loss_seconds, incident.target_rpo_seconds)
  return [
    {
      name: '장애 개요', headers: ['항목', '값'], widths: [35, 60],
      rows: [
        ['사고 ID', incident.id], ['환경', incident.environment === 'dev' ? '데모' : '운영'],
        ['상태', incidentState(incident).label], ['프로젝트 · 리전', `${incident.project} · ${incident.region}`],
        ['운영 DB ID', incident.primary_id], ['복구 DB ID', incident.target_id],
        ['복구 시간 측정 기준', measuredFrom], ['측정 시작 (KST)', incidentDate(incident.outage_at ?? incident.detected_at)],
        ['앱 정상화 확인 (KST)', incidentDate(incident.recovered_at)],
        ['실측 복구 시간', duration(incident.recovery_seconds)], ['목표 RTO', duration(incident.target_rto_seconds)],
        ['RTO 판정', rto.label], ['백업 ID', incident.backup_id ?? '—'],
        ['백업 생성 시각 (KST)', incidentDate(incident.backup_created_at)],
        ['백업 기준 손실 추정', duration(incident.estimated_loss_seconds)], ['목표 RPO', duration(incident.target_rpo_seconds)],
        ['RPO 추정치 판정', rpo.label],
      ],
    },
    {
      name: '복구 과정', headers: incidentEventHeaders, widths: [23, 28, 14, 19, 33, 55],
      rows: eventDurations(events).map(({ event, seconds }) => [
        incidentStages[event.kind].label, incidentDate(event.occurred_at), duration(seconds), event.source,
        event.subject, event.evidence ?? '—',
      ]),
    },
    {
      name: '최신 CCE 결과', headers: ['항목', '값'], widths: [28, 50],
      rows: cce ? [
        ['복구 EC2 ID', cce.node_id], ['점검 시각 (KST)', incidentDate(cce.checked_at)],
        ['양호', cce.passed], ['취약', cce.failed], ['미확인', cce.unknown],
      ] : [['상태', cceUnavailable(detail)]],
    },
  ]
}

export function exportIncidentHtml(detail: IncidentDetail) {
  const sections = reportSections(detail).map(({ name, headers, rows }) => `<h2>${name}</h2>${reportTable(headers, rows)}`).join('')
  downloadHtml(`incident-${detail.incident.id}.html`, `<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{font:15px/1.5 system-ui,sans-serif;color:#182c44;margin:28px}table{border-collapse:collapse;width:100%;margin-bottom:24px}
th,td{border:1px solid #d2deee;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e7f0fd}</style></head>
<body><h1>${title}</h1>${sections}</body></html>`)
}

export async function exportIncidentXlsx(detail: IncidentDetail) {
  const { default: writeExcel } = await import('write-excel-file/universal')
  const sheets = reportSections(detail).map(({ name, headers, rows, widths }) => reportSheet(name, [headers, ...rows], widths))
  const file = await writeExcel(sheets, { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob()
  downloadFile(`incident-${detail.incident.id}.xlsx`, file)
}
