import { auditScopeLabels } from './auditApi' /* 점검 예정 항목에 필요한 auditApi 모듈을 불러온다 */
import type { CceCheck, CceScope } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */

export function AuditScopeTags({ scopes }: { scopes: CceScope[] }) { /* 점검 예정 항목의 AuditScopeTags을 화면에 구성한다 */
  return <span className="tag-list audit-observed">{/* 점검 예정 항목 문구를 배치한다 */}
    {scopes.map((scope) => <span className="badge tag muted" key={scope}>{auditScopeLabels[scope]}</span>)}{/* scopes을 순서대로 화면에 표시한다 */}
  </span> /* 점검 예정 항목 문구를 닫는다 */
} /* AuditScopeTags의 처리 범위를 닫는다 */

export function AuditCheckList({ checks, label = '선택한 서버의 기본 점검 항목' }: { checks: CceCheck[]; label?: string }) { /* 점검 예정 항목의 AuditCheckList을 화면에 구성한다 */
  if (!checks.length) return null /* checks.length 조건에 해당하면 여기서 결과를 반환한다 */

  const groups = (['linux', 'nginx', 'postgresql'] as const).filter((scope) => checks.some((check) => check.scope === scope)) /* 그룹 목록 조건에 맞는 항목만 남긴다 */
  return ( /* 점검 예정 항목 처리 결과를 호출부에 반환한다 */
    <details className="audit-check-plan">{/* 점검 예정 항목 상세 영역을 배치한다 */}
      <summary>{label} <span className="subtle">{checks.length}종</span></summary>{/* 점검 예정 항목 펼침 제목을 배치한다 */}
      {groups.map((scope) => <section key={scope}>{/* 그룹 목록을 순서대로 화면에 표시한다 */}
        <h3>{auditScopeLabels[scope]}</h3>{/* 점검 예정 항목 항목 제목을 배치한다 */}
        <ul>{checks.filter((check) => check.scope === scope).map((check) => <li key={check.code}>{/* 점검 예정 항목 목록을 배치한다 */}
          <code>{check.code}</code><span>{check.title}</span>{check.script && <small title={check.script}>Git 스크립트</small>}{/* check.code를 코드 표시에 표시한다 */}
        </li>)}</ul>{/* 점검 예정 항목 목록 항목을 닫는다 */}
      </section>)}{/* 점검 예정 항목 구역을 닫는다 */}
    </details> /* 점검 예정 항목 상세 영역을 닫는다 */
  ) /* AuditCheckList의 인수 구성을 마친다 */
} /* AuditCheckList의 처리 범위를 닫는다 */
