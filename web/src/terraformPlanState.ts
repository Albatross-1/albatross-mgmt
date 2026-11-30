export type TerraformVariable = { name: string; label: string; type: 'integer'; value: number; minimum: number; maximum: number }
export type TerraformVariables = { revision: string; variables: TerraformVariable[] }
export type TerraformPlanChange = { address: string; actions: string[] }
export type TerraformPlan = {
  plan_id: string
  status: 'planning' | 'ready' | 'failed'
  changes: TerraformPlanChange[]
  expires_at?: string | null
  error?: string | null
}

export const terraformChangeLabels: Record<string, string> = {
  create: '생성', update: '수정', delete: '삭제', read: '조회', 'no-op': '변경 없음',
}

export function planInput(variables: TerraformVariable[], draft: Record<string, string>) {
  const pairs: [string, number][] = []
  for (const variable of variables) {
    const text = draft[variable.name]?.trim() ?? ''
    if (!/^-?\d+$/.test(text)) return undefined
    const value = Number(text)
    if (!Number.isSafeInteger(value) || value < variable.minimum || value > variable.maximum) return undefined
    pairs.push([variable.name, value])
  }
  return Object.fromEntries(pairs)
}

export function planDeadline(plan?: TerraformPlan) {
  return plan?.expires_at ? Date.parse(plan.expires_at) : NaN
}

export function hasPlanChanges(plan: TerraformPlan) {
  return plan.changes.some(({ actions }) => actions.some((action) => action !== 'no-op'))
}

export function canApprovePlan(plan: TerraformPlan | undefined, now: number) {
  return Boolean(plan && plan.status === 'ready' && planDeadline(plan) > now)
}
