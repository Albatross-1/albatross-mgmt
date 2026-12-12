import { auditScopeLabels } from './auditApi'
import type { CceCheck, CceScope } from './auditApi'

export function AuditScopeTags({ scopes }: { scopes: CceScope[] }) {
  return <span className="tag-list audit-observed">
    {scopes.map((scope) => <span className="badge tag muted" key={scope}>{auditScopeLabels[scope]}</span>)}
  </span>
}

export function AuditCheckList({ checks, label = '선택한 서버의 기본 점검 항목' }: { checks: CceCheck[]; label?: string }) {
  if (!checks.length) return null

  const groups = (['linux', 'nginx', 'postgresql'] as const).filter((scope) => checks.some((check) => check.scope === scope))
  return (
    <details className="audit-check-plan">
      <summary>{label} <span className="subtle">{checks.length}종</span></summary>
      {groups.map((scope) => <section key={scope}>
        <h3>{auditScopeLabels[scope]}</h3>
        <ul>{checks.filter((check) => check.scope === scope).map((check) => <li key={check.code}>
          <code>{check.code}</code><span>{check.title}</span>{check.script && <small title={check.script}>Git 스크립트</small>}
        </li>)}</ul>
      </section>)}
    </details>
  )
}
