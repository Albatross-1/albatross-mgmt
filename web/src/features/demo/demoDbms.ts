import type { Assessment, CheckObservation, DbmsRole, FixSnippet, Verdict } from '../audit/auditApi'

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
  fix_snippet: FixSnippet | null
}

// fix_snippet 샘플은 CCE-DBMS 1be5968 check 스크립트에 가짜 조회 결과를 넣어 받은 출력을 옮겼다.
const reloadLine = 'SELECT pg_reload_conf();   -- 현재: 위 설정 적용 전'
const expiryCaution = '주의! 만료 전에 비밀번호를 바꾸고 만료일을 다시 정하지 않으면 앱 접속이 끊깁니다'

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
    // ALTER SYSTEM은 복제되지 않아 노드마다 고칠 줄이 다르다.
    fix_snippet: {
      language: 'sql', title: '감사 기록 설정 적용',
      lines: [
        '-- 실행: 모든 노드에서 각각(ALTER SYSTEM은 복제되지 않음) | 재시작: 불필요(reload)',
        ...(writer ? [] : ["ALTER SYSTEM SET log_connections = 'on';   -- 현재: off"]),
        "ALTER SYSTEM SET log_statement = 'ddl';   -- 현재: none | 주의! ALTER ROLE ... PASSWORD 같은 문장이 로그와 Loki에 남을 수 있습니다",
        reloadLine,
      ],
    },
  }, {
    code: 'D-01', label: '기본 계정의 비밀번호, 정책 등을 변경하여 사용', status: 'pass', assessment: 'automatic',
    evidence: 'postgres 계정 비밀번호 저장됨 · 로컬 peer 인증',
    verdict_reason: 'postgres 계정에 비밀번호가 저장되어 있고 원격 trust 인증이 없어 양호입니다.',
    observations: [
      { target: 'postgres 비밀번호', current: '저장됨', expected: '저장됨', ok: true, decisive: true, note: '해시값은 표시하지 않습니다' },
      { target: 'pg_hba trust 규칙', current: '0개', expected: '0개', ok: true, decisive: true, note: null },
    ],
    fix_snippet: null,
  }, {
    code: 'D-03', label: '비밀번호 사용 기간 및 복잡도를 기관의 정책에 맞도록 설정', status: 'fail', assessment: 'automatic',
    evidence: '비밀번호 있는 로그인 역할 3개, 만료일 미설정 1개. 만료일 미설정: app; 90일 초과: old; 복잡도 정책 미적용(passwordcheck 모듈 미적용)',
    verdict_reason: 'shared_preload_libraries, app, old(이)가 비밀번호 사용기간(90일 이내 만료) 또는 복잡도 기준을 어겨 취약입니다.',
    observations: [
      { target: 'shared_preload_libraries', current: '(비어 있음)', expected: 'passwordcheck 포함', ok: false, decisive: true,
        note: 'passwordcheck 복잡도 모듈, 바꾸려면 재시작 필요' },
      { target: 'app', current: '만료일 미설정', expected: '90일 이내 만료', ok: false, decisive: true, note: null },
      { target: 'old', current: '400일 후 만료', expected: '90일 이내 만료', ok: false, decisive: true, note: null },
      { target: '비밀번호 방식 원격 규칙(pg_hba)', current: '0건', expected: null, ok: null, decisive: false,
        note: 'md5·scram-sha-256·password, 외부 인증 기준에서는 0건이어야 함' },
      { target: 'postgres', current: '10일 후 만료', expected: '90일 이내 만료', ok: true, decisive: false, note: '보호 역할(자동 조치 제외)' },
    ],
    // 역할은 복제되므로 두 노드의 조각이 같다. 화면에는 한 번만 나온다.
    fix_snippet: {
      language: 'sql', title: '비밀번호 만료일·복잡도 정책 적용',
      lines: [
        '-- 실행: writer(primary)에서만(복잡도 모듈은 모든 노드) | 재시작: 불필요(복잡도 모듈만 필요)',
        '-- shared_preload_libraries에 passwordcheck 추가 (모든 노드, 재시작 필요, Patroni는 patronictl edit-config) (현재: (비어 있음))',
        `ALTER ROLE "app" VALID UNTIL '2027-03-15';   -- 현재: 만료일 미설정, 기준 90일 이내 | ${expiryCaution}`,
        `ALTER ROLE "old" VALID UNTIL '2027-03-15';   -- 현재: 400일 후 만료, 기준 90일 이내 | ${expiryCaution}`,
      ],
    },
  }, {
    code: 'D-25', label: '주기적 보안 패치 및 벤더 권고 사항 적용', status: 'unknown', assessment: 'manual',
    evidence: '가동 PostgreSQL server_version_num=160004. 기준값 D-25.minimum_version_num.16가 지정되지 않아 판정을 보류합니다.',
    verdict_reason: '기준값 D-25.minimum_version_num.16이 없어 server_version 16.4가 최신 보안 패치를 반영했는지 사람이 PostgreSQL 보안 공지와 비교해야 하며, D-25.minimum_version_num.16 값을 지정하면 자동 판정됩니다.',
    observations: [
      { target: '기준값 D-25.minimum_version_num.16', current: '미지정', expected: '보안 패치가 반영된 최소 server_version_num', ok: null,
        decisive: true, note: '지정하면 자동 판정됩니다.' },
      { target: 'server_version', current: '16.4', expected: null, ok: null, decisive: true, note: '배포판 패키지 정보가 함께 표시될 수 있음' },
      { target: 'server_version_num', current: '160004', expected: null, ok: null, decisive: true, note: '메이저 16' },
    ],
    fix_snippet: {
      language: 'json', title: 'D-25 기준값 추가 — 자리표시자를 최신 보안 패치 server_version_num 숫자로 바꾸세요',
      lines: [
        '// cce-baseline.json 최상위 객체에 추가(앞 항목 뒤 쉼표 필요, // 주석은 지우고 넣기) | 재시작: 불필요',
        '"D-25": {"minimum_version_num": {"16": "<postgresql.org/support/security 기준 최신 마이너 번호(숫자)>"}}   // 현재: 기준값 미지정, server_version_num 160004 (16.4)',
      ],
    },
  }]
}
