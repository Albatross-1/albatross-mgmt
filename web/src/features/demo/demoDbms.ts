import type { Assessment, CheckObservation, DbmsRole, Verdict } from '../audit/auditApi'

// 화면 확인용 DBMS 노드. EC2 ID는 실제 계정과 무관한 데모 값이다.
export const demoDbmsNodes: Record<string, { role: DbmsRole; instanceId: string }> = {
  'db-01': { role: 'writer', instanceId: 'i-0de0000000000d001' },
  'db-restore-01': { role: 'streaming', instanceId: 'i-0de0000000000d002' },
}

type DemoCheck = {
  code: string
  label: string
  status: Verdict
  assessment: Assessment
  evidence: string
  verdict_reason: string
  observations: CheckObservation[]
}

export function demoDbmsChecks(role: DbmsRole): DemoCheck[] {
  const writer = role === 'writer'
  return [{
    code: 'D-26', label: '데이터베이스의 접근, 변경, 삭제 등의 감사 기록이 기관의 감사 기록 정책에 적합하도록 설정', status: 'fail', assessment: 'automatic',
    evidence: writer ? 'log_statement none · 기준 ddl' : 'log_statement none · log_connections off',
    verdict_reason: writer
      ? 'log_statement가 기관 감사 기록 정책(required_settings)과 달라 취약입니다.'
      : 'log_statement와 log_connections가 기관 감사 기록 정책(required_settings)과 달라 취약입니다.',
    observations: [
      { target: 'log_statement', current: 'none', expected: 'ddl', ok: false, decisive: true, note: 'SQL 문 기록 범위, 노드별 설정' },
      { target: 'log_connections', current: writer ? 'on' : 'off', expected: 'on', ok: writer, decisive: !writer, note: '접속 기록' },
      { target: 'log_disconnections', current: 'on', expected: 'on', ok: true, decisive: false, note: '접속 종료 기록' },
      { target: 'primary_conninfo', current: writer ? '(설정 없음)' : 'host=db-01 user=replicator password=(값 숨김)', expected: null, ok: null,
        decisive: false, note: '비밀번호는 값만 가립니다' },
    ],
  }, {
    code: 'D-01', label: '기본 계정의 비밀번호, 정책 등을 변경하여 사용', status: 'pass', assessment: 'automatic',
    evidence: 'postgres 계정 비밀번호 저장됨 · 로컬 peer 인증',
    verdict_reason: 'postgres 계정에 비밀번호가 저장되어 있고 원격 trust 인증이 없어 양호입니다.',
    observations: [
      { target: 'postgres 비밀번호', current: '저장됨', expected: '저장됨', ok: true, decisive: true, note: '해시값은 표시하지 않습니다' },
      { target: 'pg_hba trust 규칙', current: '0개', expected: '0개', ok: true, decisive: true, note: null },
    ],
  }, {
    code: 'D-03', label: '비밀번호 사용 기간 및 복잡도를 기관의 정책에 맞도록 설정', status: 'unknown', assessment: 'manual', evidence: '기관 비밀번호 정책 기준값 없음',
    verdict_reason: 'max_password_days 기준값이 없어 수동 확인이 필요합니다. 기준값을 넣으면 자동 판정됩니다.',
    observations: [
      { target: 'max_password_days', current: '(기준값 없음)', expected: null, ok: null, decisive: true, note: '기관 정책(D-03)' },
      { target: 'app 계정 만료일', current: '없음', expected: null, ok: null, decisive: false, note: 'rolvaliduntil' },
    ],
  }]
}
