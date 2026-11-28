import { Cloud } from 'lucide-react'
import type { ManagedStack } from './stackScope'

export function StackSelector({ stacks, active, onSelect }: { stacks: ManagedStack[]; active?: string; onSelect: (id: string) => void }) {
  if (!stacks.length) return null
  return <div className="console-stack-switch" role="group" aria-label="AWS 환경 선택">
    {stacks.map((stack) => <button key={stack.stack_id} type="button" aria-pressed={active === stack.stack_id} onClick={() => onSelect(stack.stack_id)}>
      <span className="console-stack-icon"><Cloud size={18} aria-hidden="true" /></span>
      <span><strong>{stack.display_name}</strong><small>{stack.project}</small></span>
      <span className="console-stack-scope"><small>{stack.region}</small>{stack.os && stack.os !== stack.display_name && <small>{stack.os}</small>}</span>
    </button>)}
  </div>
}
