import type { FixDescription, FixResult } from './auditApi'

const isDbms = (code: string) => code.startsWith('D-')
const primaryOnly = new Set(['D-02', 'D-03'])
const everyNode = new Set(['D-08', 'D-14', 'D-26'])

/** 항목 설명이 항상 동의를 요구하거나, CCE-DBMS 미리보기 계획이 이번 변경에 동의를 요구하는지 확인한다. */
export function fixNeedsConsent(code: string, fix: FixDescription, preview?: FixResult | null) {
  return fix.requires_consent || (isDbms(code) && preview?.consent_required === true)
}

export function fixNodeNotice(code: string) {
  if (primaryOnly.has(code)) return 'primary에서 실행하세요. 변경은 standby로 복제되며, standby에서 실행하면 건너뜁니다.'
  if (everyNode.has(code)) return '이 노드에만 적용됩니다. primary와 standby에서 각각 실행하세요.'
}

export function fixOutcomeNotice(code: string, result?: FixResult | null) {
  if (!result || !isDbms(code)) return
  if (result.outcome === 'no_change' && result.reason_code === 'standby_skipped') {
    return { label: '건너뜀', message: 'standby 노드라 변경하지 않았습니다. primary 서버의 보고서에서 실행하세요.' }
  }
  if (result.outcome === 'incomplete' && result.reason_code === 'manual_action_required' && result.changed && result.backup_id) {
    return { label: '부분 적용', message: '자동으로 바꿀 수 있는 설정은 적용했습니다. 남은 수동 조치를 확인하세요. 적용한 변경은 롤백할 수 있습니다.' }
  }
}
