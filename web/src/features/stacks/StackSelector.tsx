import { Cloud, Pencil } from 'lucide-react' /* 스택 선택에 쓸 아이콘을 선택한다 */
import type { AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { ManagedStack } from './stackScope' /* stackScope에서 타입 정보만 가져온다 */

export function StackSelector({ stacks, active, inventory, onSelect, onSettings }: { /* 스택 선택의 StackSelector을 화면에 구성한다 */
  stacks: ManagedStack[]; active?: string; inventory?: AwsInventory; onSelect: (id: string) => void /* 스택 목록 항목에 대응하는 값을 지정한다 */
  onSettings?: (stack: ManagedStack, trigger: HTMLButtonElement) => void /* onSettings 호출에 필요한 인수를 정한다 */
}) { /* StackSelector의 처리 단계를 마친다 */
  if (!stacks.length) return null /* stacks.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <div className="console-stack-switch" role="group" aria-label="AWS 환경 선택">{/* 스택 선택 영역을 배치한다 */}
    {stacks.map((stack) => { /* 스택 목록을 순서대로 화면에 표시한다 */
      const selected = stack.stack_id === active /* 선택한 값을 결정할 조건을 비교한다 */
      const current = selected ? inventory : undefined /* 조건에 맞춰 현재를 선택한다 */
      const zones = current && new Set(current.subnets.map(({ availability_zone }) => availability_zone)).size /* 영역 목록 항목의 중복을 없앤다 */
      return <div className="console-stack-card" key={stack.stack_id} data-selected={selected}>{/* 스택 선택 영역을 배치한다 */}
        <button className="console-stack-select" type="button" aria-pressed={selected} onClick={() => onSelect(stack.stack_id)}>{/* 스택 선택 작업 버튼을 화면에 배치한다 */}
          <span className="console-stack-icon"><Cloud size={18} aria-hidden="true" /></span>{/* 스택 선택의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <span>
            <strong>{stack.display_name}</strong>
            <small className="mono">{stack.stack_id}</small>{/* 구성 전에도 등록할 때 발급한 ID를 그대로 표시한다. */}
            {stack.vpc_mode === 'terraform' && stack.configuration_id && <small>Terraform · {stack.configuration_id}</small>}
            {stack.vpc_mode === 'existing' && stack.terraform_available === false && <small>관측 전용</small>}{/* 표시 조건에 맞는 스택 선택 내용만 렌더링한다 */}
          </span>{/* 스택 선택 문구를 닫는다 */}
          <span className="console-stack-scope">{/* 스택 선택 문구를 배치한다 */}
            {current?.vpc ? <><small className="mono">{current.vpc.cidrs.join(' · ')}</small><small>AZ {zones}개 · EC2 {current.instances.length}대</small></> /* 표시 조건에 맞는 스택 선택 내용만 렌더링한다 */
              : <><small>{stack.region}</small>{stack.vpc_id && <small className="mono">{stack.vpc_id}</small>}</>}{/* 스택 선택 조건이 거짓일 때 사용할 값을 정한다 */}
          </span>{/* 스택 선택 문구를 닫는다 */}
        </button>{/* 스택 선택 버튼을 닫는다 */}
        {onSettings && <button className="console-stack-settings" type="button" aria-haspopup="dialog" /* 표시 조건에 맞는 스택 선택 내용만 렌더링한다 */
          aria-label={stack.display_name + ' 스택 설정'} title="스택 설정" /* 스택 선택에서 보조 기기가 읽을 이름을 지정한다 */
          onClick={(event) => onSettings(stack, event.currentTarget)}><Pencil size={17} aria-hidden="true" /></button>}{/* 스택 선택에서 클릭할 때 처리할 작업을 연결한다 */}
      </div> /* 스택 선택 영역을 닫는다 */
    })}{/* StackSelector의 처리 범위를 닫는다 */}
  </div> /* 스택 선택 영역을 닫는다 */
} /* StackSelector의 처리 범위를 닫는다 */
