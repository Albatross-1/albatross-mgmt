import type { FixDescription, FixJob, FixResult } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */

const primaryOnly = new Set(['D-02', 'D-03']) /* primaryOnly 항목의 중복을 없앤다 */
const everyNode = new Set(['D-08', 'D-14', 'D-26']) /* everyNode 항목의 중복을 없앤다 */

/** 항목 설명이 항상 동의를 요구하거나, CCE-DBMS 미리보기 계획이 이번 변경에 동의를 요구하는지 확인한다. */
export function fixNeedsConsent(code: string, fix: FixDescription, preview?: FixResult | null) { /* 코드, 조치를 받아 조치 결과의 fixNeedsConsent 작업을 처리한다 */
  return fix.requires_consent || (code === 'D-26' && preview?.consent_required === true) /* 조치 결과의 조건 충족 여부를 반환한다 */
} /* fixNeedsConsent의 처리 범위를 닫는다 */

export function fixNodeNotice(code: string) { /* 코드를 받아 조치 결과의 fixNodeNotice 작업을 처리한다 */
  if (primaryOnly.has(code)) return 'primary에서 실행하세요. 변경은 standby로 복제되며, standby에서 실행하면 건너뜁니다.' /* primaryOnly.has 조건에 해당하면 여기서 결과를 반환한다 */
  if (everyNode.has(code)) return '이 노드에만 적용됩니다. primary와 standby에서 각각 실행하세요.' /* everyNode.has 조건에 해당하면 여기서 결과를 반환한다 */
} /* fixNodeNotice의 처리 범위를 닫는다 */

export function fixOutcomeNotice(code: string, result?: FixResult | null) { /* 코드, 결과를 받아 조치 결과의 fixOutcomeNotice 작업을 처리한다 */
  if (!result || !(primaryOnly.has(code) || everyNode.has(code))) return /* 결과 조건이 성립하지 않는 경우를 처리한다 */
  if (result.outcome === 'no_change' && result.reason_code === 'standby_skipped') { /* result.outcome 값이 비교 기준과 일치하는지 확인한다 */
    return { label: '건너뜀', message: 'standby 노드라 변경하지 않았습니다. primary 서버의 보고서에서 실행하세요.' } /* 조치 결과 처리 결과를 호출부에 반환한다 */
  } /* fixOutcomeNotice의 처리 범위를 닫는다 */
  if (result.outcome === 'incomplete' && result.reason_code === 'manual_action_required' && result.changed && result.backup_id) { /* result.outcome 값이 비교 기준과 일치하는지 확인한다 */
    return { label: '부분 적용', message: '자동으로 바꿀 수 있는 설정은 적용했습니다. 남은 수동 조치를 확인하세요. 적용한 변경은 롤백할 수 있습니다.' } /* 조치 결과 처리 결과를 호출부에 반환한다 */
  } /* fixOutcomeNotice의 처리 범위를 닫는다 */
} /* fixOutcomeNotice의 처리 범위를 닫는다 */

// 백업 저장이 끝난 뒤에도 새 보고서가 저장될 때까지 같은 요청을 추적한다.
export function fixPending(job?: FixJob | null) {
  return job?.state === 'queued' || job?.state === 'running'
    || job?.recheck_state === 'queued' || job?.recheck_state === 'running'
}

const stageLabels = {
  preview: '변경 계획 확인 중', verifying: '현재 설정 재확인 중', applying: '변경 적용 중', rollback: '백업 복원 중',
}

export function fixProgress(job?: FixJob | null) {
  if (!job || !fixPending(job)) return undefined
  if (job.state === 'queued' || job.recheck_state === 'queued') {
    const step = job.recheck_state === 'queued' ? '재점검' : '실행'
    return step + ' 대기' + (job.queue_position ? ' · ' + job.queue_position + '번째' : '')
  }
  if (job.recheck_state === 'running') return job.code + ' 및 관련 항목 재점검 중'
  if (job.stage) return stageLabels[job.stage]
  return job.operation === 'apply' ? '조치 진행 중' : stageLabels[job.operation]
}
