import { useId } from 'react' /* 구성 선택에 필요한 React 기능을 불러온다 */
import type { TerraformConfigurations } from './terraformPlanState' /* terraformPlanState에서 타입 정보만 가져온다 */

export function TerraformConfigurationSelect({ configurations, value, onChange, disabled, requireSelection }: { /* 구성 선택의 TerraformConfigurationSelect을 화면에 구성한다 */
  configurations: TerraformConfigurations['configurations'] /* configurations 항목에 대응하는 값을 지정한다 */
  value: string /* 값 항목에 대응하는 값을 지정한다 */
  onChange: (id: string) => void /* 구성 선택에서 입력값이 바뀔 때 상태를 갱신한다 */
  requireSelection?: boolean /* 미구성 스택에서는 직접 폴더를 선택해야 한다 */
  disabled?: boolean /* 비활성 상태 항목에 대응하는 값을 지정한다 */
}) { /* TerraformConfigurationSelect의 처리 단계를 마친다 */
  const id = useId() /* 구성 선택에서 ID를 관리할 훅을 호출한다 */
  return <div className="console-plan-configuration">{/* 구성 선택 영역을 배치한다 */}
    <label htmlFor={id}>{requireSelection ? 'Terraform 폴더' : 'Terraform 구성'}</label>{/* 구성 선택 입력 안내를 배치한다 */}
    <select id={id} value={value} disabled={disabled} onChange={(event) => onChange(event.currentTarget.value)}>{/* 구성 선택 선택 목록을 배치한다 */}
      {requireSelection && <option value="" disabled>폴더 선택</option>}{/* 임의의 첫 폴더로 계획하지 않도록 선택을 기다린다 */}
      {configurations.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}{/* configurations을 순서대로 화면에 표시한다 */}
    </select>{/* 구성 선택 선택 목록을 닫는다 */}
  </div> /* 구성 선택 영역을 닫는다 */
} /* TerraformConfigurationSelect의 처리 범위를 닫는다 */
