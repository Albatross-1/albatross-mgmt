import { CircleAlert } from 'lucide-react' /* 작업 안내에 쓸 아이콘을 선택한다 */
import type { OperationGuidance } from '../operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */

export function OperationFeedback({ action, guidance }: { action?: string; guidance?: OperationGuidance }) { /* 작업 안내의 OperationFeedback을 화면에 구성한다 */
  return <div className="console-operation-feedback" role="status">{/* 작업 안내 영역을 배치한다 */}
    {action && guidance && <div>{/* 표시 조건에 맞는 작업 안내 내용만 렌더링한다 */}
      <CircleAlert size={18} aria-hidden="true" />{/* 작업 안내의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <div><strong>{action}</strong><p>{guidance.reason}</p><p>{guidance.next}</p></div>{/* 작업 안내 영역을 배치한다 */}
    </div>}{/* 작업 안내 영역을 닫는다 */}
  </div> /* 작업 안내 영역을 닫는다 */
} /* OperationFeedback의 처리 범위를 닫는다 */
