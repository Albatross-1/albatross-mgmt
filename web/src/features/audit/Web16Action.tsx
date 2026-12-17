import { FileSearch, Wrench } from 'lucide-react' /* WEB-16 조치에 쓸 아이콘을 선택한다 */
import { FixConfirm } from './FixConfirm' /* WEB-16 조치에 필요한 FixConfirm 모듈을 불러온다 */
import type { Web16Change } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */

export function Web16Action({ nodeName, evidence, change, progress, error, busy, onPlan, onApply }: { /* WEB-16 조치의 Web16Action을 화면에 구성한다 */
  nodeName: string /* 노드 이름 항목에 대응하는 값을 지정한다 */
  evidence: string /* 판정 근거 항목에 대응하는 값을 지정한다 */
  change?: Web16Change | null /* 변경 항목에 대응하는 값을 지정한다 */
  progress?: string /* 진행률 항목에 대응하는 값을 지정한다 */
  error?: string | null /* 오류 항목에 대응하는 값을 지정한다 */
  busy?: boolean /* 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  onPlan: () => void /* onPlan 호출에 필요한 인수를 정한다 */
  onApply: () => void /* onApply 호출에 필요한 인수를 정한다 */
}) { /* Web16Action의 처리 단계를 마친다 */
  const actionable = change && change.before.status === 'fail' && change.edits > 0 /* actionable 값을 결정할 조건을 비교한다 */

  return ( /* WEB-16 조치 처리 결과를 호출부에 반환한다 */
    <section className="web16-action" aria-label="WEB-16 변경 계획과 조치">{/* WEB-16 조치 구역을 배치한다 */}
      {change && <div className="web16-plan">{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
        <h4>변경 계획</h4>{/* ‘변경 계획’ 세부 제목을 표시한다 */}
        <dl>{/* WEB-16 조치 설명 목록을 배치한다 */}
          <div><dt>대상 파일</dt><dd><code>{change.file}</code></dd></div>{/* ‘대상 파일’ 영역을 표시한다 */}
          {change.edits > 0 && <div><dt>변경 {change.edits}건</dt><dd><code>{change.directive}</code></dd></div>}{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
          {change.before.evidence !== evidence && <div><dt>현재 근거</dt><dd>{change.before.evidence}</dd></div>}{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
        </dl>{/* WEB-16 조치 설명 목록을 닫는다 */}
        {!actionable && <p className="subtle">{change.message} 현재 상태를 다시 점검하세요.</p>}{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
      </div>}{/* WEB-16 조치 영역을 닫는다 */}
      {progress && <p className="subtle" role="status">{progress}</p>}{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
      {error && <p className="web16-error" role="alert">{error}</p>}{/* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */}
      <div className="button-group">{/* WEB-16 조치 영역을 배치한다 */}
        <button className={`btn ${change ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={busy || Boolean(progress)} onClick={onPlan}>{/* WEB-16 조치 작업 버튼을 화면에 배치한다 */}
          <FileSearch size={16} aria-hidden="true" />{change ? '계획 다시 확인' : '변경 계획 확인'}{/* WEB-16 조치의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </button>{/* WEB-16 조치 버튼을 닫는다 */}
        {actionable && <FixConfirm title="WEB-16 적용 및 재점검" disabled={busy || Boolean(progress)} /* 표시 조건에 맞는 WEB-16 조치 내용만 렌더링한다 */
          trigger={<><Wrench size={16} aria-hidden="true" />적용 및 재점검</>} onConfirm={onApply}>{/* 계기를 하위 컴포넌트에 전달한다 */}
          <p><strong>{nodeName}</strong>의 Nginx 설정을 변경합니다. 구문 검사와 reload 후 WEB-16을 재점검합니다.</p>{/* 노드 이름을 문단에 표시한다 */}
          <p><code>{change.file}</code><br /><code>{change.directive}</code></p>{/* change.file를 문단에 표시한다 */}
        </FixConfirm>}{/* WEB-16 조치 FixConfirm을 닫는다 */}
      </div>{/* WEB-16 조치 영역을 닫는다 */}
    </section> /* WEB-16 조치 구역을 닫는다 */
  ) /* Web16Action의 인수 구성을 마친다 */
} /* Web16Action의 처리 범위를 닫는다 */
