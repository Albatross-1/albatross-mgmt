import { useId } from 'react'
import type { TerraformConfigurations } from './terraformPlanState'

export function TerraformConfigurationSelect({ configurations, value, onChange, disabled }: {
  configurations: TerraformConfigurations['configurations']
  value: string
  onChange: (id: string) => void
  disabled?: boolean
}) {
  const id = useId()
  return <div className="console-plan-configuration">
    <label htmlFor={id}>Terraform 구성</label>
    <select id={id} value={value} disabled={disabled} onChange={(event) => onChange(event.currentTarget.value)}>
      {configurations.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
    </select>
  </div>
}
