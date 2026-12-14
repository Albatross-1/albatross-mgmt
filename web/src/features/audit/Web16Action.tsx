import { FileSearch, Wrench } from 'lucide-react'
import { FixConfirm } from './FixConfirm'
import type { Web16Change } from './auditApi'

export function Web16Action({ nodeName, evidence, change, progress, error, busy, onPlan, onApply }: {
  nodeName: string
  evidence: string
  change?: Web16Change | null
  progress?: string
  error?: string | null
  busy?: boolean
  onPlan: () => void
  onApply: () => void
}) {
  const actionable = change && change.before.status === 'fail' && change.edits > 0

  return (
    <section className="web16-action" aria-label="WEB-16 변경 계획과 조치">
      {change && <div className="web16-plan">
        <h4>변경 계획</h4>
        <dl>
          <div><dt>대상 파일</dt><dd><code>{change.file}</code></dd></div>
          {change.edits > 0 && <div><dt>변경 {change.edits}건</dt><dd><code>{change.directive}</code></dd></div>}
          {change.before.evidence !== evidence && <div><dt>현재 근거</dt><dd>{change.before.evidence}</dd></div>}
        </dl>
        {!actionable && <p className="subtle">{change.message} 현재 상태를 다시 점검하세요.</p>}
      </div>}
      {progress && <p className="subtle" role="status">{progress}</p>}
      {error && <p className="web16-error" role="alert">{error}</p>}
      <div className="button-group">
        <button className={`btn ${change ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={busy || Boolean(progress)} onClick={onPlan}>
          <FileSearch size={16} aria-hidden="true" />{change ? '계획 다시 확인' : '변경 계획 확인'}
        </button>
        {actionable && <FixConfirm title="WEB-16 적용 및 재점검" disabled={busy || Boolean(progress)}
          trigger={<><Wrench size={16} aria-hidden="true" />적용 및 재점검</>} onConfirm={onApply}>
          <p><strong>{nodeName}</strong>의 Nginx 설정을 변경합니다. 구문 검사와 reload 후 WEB-16을 재점검합니다.</p>
          <p><code>{change.file}</code><br /><code>{change.directive}</code></p>
        </FixConfirm>}
      </div>
    </section>
  )
}
