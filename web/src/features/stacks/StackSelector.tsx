import { Cloud, Pencil } from 'lucide-react'
import type { AwsInventory } from '../../observations/awsInventory'
import type { ManagedStack } from './stackScope'

export function StackSelector({ stacks, active, inventory, onSelect, onSettings }: {
  stacks: ManagedStack[]; active?: string; inventory?: AwsInventory; onSelect: (id: string) => void
  onSettings?: (stack: ManagedStack, trigger: HTMLButtonElement) => void
}) {
  if (!stacks.length) return null
  return <div className="console-stack-switch" role="group" aria-label="AWS 환경 선택">
    {stacks.map((stack) => {
      const selected = stack.stack_id === active
      const current = selected ? inventory : undefined
      const zones = current && new Set(current.subnets.map(({ availability_zone }) => availability_zone)).size
      return <div className="console-stack-card" key={stack.stack_id} data-selected={selected}>
        <button className="console-stack-select" type="button" aria-pressed={selected} onClick={() => onSelect(stack.stack_id)}>
          <span className="console-stack-icon"><Cloud size={18} aria-hidden="true" /></span>
          <span><strong>{stack.display_name}</strong><small>{stack.vpc_mode === 'terraform' ? 'Terraform · ' + stack.configuration_id : stack.project}</small>
            {stack.vpc_mode === 'existing' && stack.terraform_available === false && <small>관측 전용</small>}
          </span>
          <span className="console-stack-scope">
            {current?.vpc ? <><small className="mono">{current.vpc.cidrs.join(' · ')}</small><small>AZ {zones}개 · EC2 {current.instances.length}대</small></>
              : <><small>{stack.region}</small>{stack.vpc_id && <small className="mono">{stack.vpc_id}</small>}</>}
          </span>
        </button>
        {onSettings && <button className="console-stack-settings" type="button" aria-haspopup="dialog"
          aria-label={stack.display_name + ' 스택 설정'} title="스택 설정"
          onClick={(event) => onSettings(stack, event.currentTarget)}><Pencil size={17} aria-hidden="true" /></button>}
      </div>
    })}
  </div>
}
