import { CircleAlert } from 'lucide-react'
import type { OperationGuidance } from '../operationGuidance'

export function OperationFeedback({ action, guidance }: { action?: string; guidance?: OperationGuidance }) {
  return <div className="console-operation-feedback" role="status">
    {action && guidance && <div>
      <CircleAlert size={18} aria-hidden="true" />
      <div><strong>{action}</strong><p>{guidance.reason}</p><p>{guidance.next}</p></div>
    </div>}
  </div>
}
