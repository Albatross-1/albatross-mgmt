import { cceUnavailable, duration, eventDurations, incidentDate, incidentStages, incidentState, objectiveStatus } from './incidentData' /* 사고 보고서에 필요한 incidentData 모듈을 불러온다 */
import type { IncidentDetail } from './incidentData' /* incidentData에서 타입 정보만 가져온다 */
import { downloadFile, downloadHtml } from '../reports/reportDownload' /* 사고 보고서에 필요한 reportDownload 모듈을 불러온다 */
import { reportSheet, reportTable } from '../reports/reportExports' /* 사고 보고서에 필요한 reportExports 모듈을 불러온다 */

export const incidentEventHeaders = ['단계', '시각 (KST)', '소요', '출처', '대상', '근거'] /* 사고 보고서의 사고 이벤트 헤더를 정한다 */
const title = '통합 사고 보고서' /* 사고 보고서의 제목을 정한다 */

function reportSections(detail: IncidentDetail) { /* 상세 정보를 받아 사고 보고서의 reportSections 작업을 처리한다 */
  const { incident, events, cce } = detail /* 사고 보고서의 사고를 정한다 */
  const measuredFrom = incident.outage_at ? '장애 발생 기준' : 'EC2 중지·종료 감지 기준' /* 조건에 맞춰 measuredFrom을 선택한다 */
  const rto = objectiveStatus(incident.recovery_seconds, incident.target_rto_seconds) /* objectiveStatus 호출 결과를 rto 값으로 사용한다 */
  const rpo = objectiveStatus(incident.estimated_loss_seconds, incident.target_rpo_seconds) /* objectiveStatus 호출 결과를 rpo 값으로 사용한다 */
  return [ /* 사고 보고서 처리 결과를 호출부에 반환한다 */
    { /* reportSections 처리에 필요한 값을 이어서 지정한다 */
      name: '장애 개요', headers: ['항목', '값'], widths: [35, 60], /* 이름 값에 표시할 문구를 연결한다 */
      rows: [ /* 조회한 행 항목에 대응하는 값을 지정한다 */
        ['사고 ID', incident.id], ['환경', incident.environment === 'dev' ? '데모' : '운영'], /* 사고 보고서 값과 기대값을 비교한다 */
        ['상태', incidentState(incident).label], ['프로젝트 · 리전', `${incident.project} · ${incident.region}`], /* ‘상태’ 문구를 사고 보고서에 포함한다 */
        ['운영 DB ID', incident.primary_id], ['복구 DB ID', incident.target_id], /* ‘운영’ 문구를 사고 보고서에 포함한다 */
        ['복구 시간 측정 기준', measuredFrom], ['측정 시작 (KST)', incidentDate(incident.outage_at ?? incident.detected_at)], /* ‘복구 시간 측정 기준’ 문구를 사고 보고서에 포함한다 */
        ['앱 정상화 확인 (KST)', incidentDate(incident.recovered_at)], /* ‘앱 정상화 확인’ 문구를 사고 보고서에 포함한다 */
        ['실측 복구 시간', duration(incident.recovery_seconds)], ['목표 RTO', duration(incident.target_rto_seconds)], /* ‘실측 복구 시간’ 문구를 사고 보고서에 포함한다 */
        ['RTO 판정', rto.label], ['백업 ID', incident.backup_id ?? '—'], /* ‘판정’ 문구를 사고 보고서에 포함한다 */
        ['백업 생성 시각 (KST)', incidentDate(incident.backup_created_at)], /* ‘백업 생성 시각’ 문구를 사고 보고서에 포함한다 */
        ['백업 기준 손실 추정', duration(incident.estimated_loss_seconds)], ['목표 RPO', duration(incident.target_rpo_seconds)], /* ‘백업 기준 손실 추정’ 문구를 사고 보고서에 포함한다 */
        ['RPO 추정치 판정', rpo.label], /* ‘추정치 판정’ 문구를 사고 보고서에 포함한다 */
      ], /* reportSections의 값 구성을 마친다 */
    }, /* reportSections의 처리 범위를 닫는다 */
    { /* reportSections 처리에 필요한 값을 이어서 지정한다 */
      name: '복구 과정', headers: incidentEventHeaders, widths: [23, 28, 14, 19, 33, 55], /* 이름 값에 표시할 문구를 연결한다 */
      rows: eventDurations(events).map(({ event, seconds }) => [ /* 조회한 행 항목에 대응하는 값을 지정한다 */
        incidentStages[event.kind].label, incidentDate(event.occurred_at), duration(seconds), event.source, /* incidentStages을 reportSections 처리에 사용한다 */
        event.subject, event.evidence ?? '—', /* 이벤트를 reportSections 처리에 사용한다 */
      ]), /* reportSections의 값 구성을 마친다 */
    }, /* reportSections의 처리 범위를 닫는다 */
    { /* reportSections 처리에 필요한 값을 이어서 지정한다 */
      name: '최신 CCE 결과', headers: ['항목', '값'], widths: [28, 50], /* 이름 값에 표시할 문구를 연결한다 */
      rows: cce ? [ /* 조회한 행 항목에 대응하는 값을 지정한다 */
        ['복구 EC2 ID', cce.node_id], ['점검 시각 (KST)', incidentDate(cce.checked_at)], /* ‘복구’ 문구를 사고 보고서에 포함한다 */
        ['양호', cce.passed], ['취약', cce.failed], ['미확인', cce.unknown], /* ‘양호’ 문구를 사고 보고서에 포함한다 */
      ] : [['상태', cceUnavailable(detail)]], /* ‘상태’ 문구를 사고 보고서에 포함한다 */
    }, /* reportSections의 처리 범위를 닫는다 */
  ] /* reportSections의 값 구성을 마친다 */
} /* reportSections의 처리 범위를 닫는다 */

export function exportIncidentHtml(detail: IncidentDetail) { /* 사고 보고서에서 사고 HTML을 내보낸다 */
  const sections = reportSections(detail).map(({ name, headers, rows }) => `<h2>${name}</h2>${reportTable(headers, rows)}`).join('') /* 각 항목을 변환해 sections을 만든다 */
  downloadHtml(`incident-${detail.incident.id}.html`, `<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{font:15px/1.5 system-ui,sans-serif;color:#182c44;margin:28px}table{border-collapse:collapse;width:100%;margin-bottom:24px}
th,td{border:1px solid #d2deee;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e7f0fd}</style></head>
<body><h1>${title}</h1>${sections}</body></html>`) /* 1행 사고, 상세 정보, ID를 사고 보고서 본문에 포함한다 · 2행 사고 보고서 meta를 배치한다 · 3행 사고 보고서 style를 배치한다 · 4행 문자열, 왼쪽, 위쪽을 사고 보고서 본문에 포함한다 · 사고 보고서 body를 배치한다 */
} /* exportIncidentHtml의 처리 범위를 닫는다 */

export async function exportIncidentXlsx(detail: IncidentDetail) { /* 사고 보고서에서 incident_xlsx을 내보낸다 */
  const { default: writeExcel } = await import('write-excel-file/universal') /* 비동기 작업을 마친 뒤 default: writeExcel을 받는다 */
  const sheets = reportSections(detail).map(({ name, headers, rows, widths }) => reportSheet(name, [headers, ...rows], widths)) /* 각 항목을 변환해 sheets을 만든다 */
  const file = await writeExcel(sheets, { fontFamily: '맑은 고딕', fontSize: 10 }).toBlob() /* 비동기 작업을 마친 뒤 파일을 받는다 */
  downloadFile(`incident-${detail.incident.id}.xlsx`, file) /* 사고 보고서에서 downloadFile를 호출한다 */
} /* exportIncidentXlsx의 처리 범위를 닫는다 */
