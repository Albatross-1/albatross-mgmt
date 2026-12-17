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

type Configuration = { id: string; label: string }
export type TerraformConfigurations = { configurations: Configuration[]; active_configuration_id: string }
export type TerraformConfigurationPlan = Omit<TerraformPlan, 'status'> & {
  configuration_id: string
  status: TerraformPlan['status'] | 'no_changes'
  output_change_count?: number
  telegram_sync?: boolean
  blocked_changes?: { address: string; action: string }[]
}
type ReviewedPlan = TerraformPlan | TerraformConfigurationPlan

export const terraformChangeLabels: Record<string, string> = {
  create: '생성', update: '수정', delete: '삭제', read: '조회', 'no-op': '변경 없음',
  replace: '교체', move: '이동', import: '가져오기', unsupported: '지원되지 않는 변경',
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

export function planDeadline(plan?: ReviewedPlan) {
  return plan?.expires_at ? Date.parse(plan.expires_at) : NaN
}

export function hasPlanChanges(plan: Pick<TerraformPlan, 'changes'>) {
  return plan.changes.some(({ actions }) => actions.some((action) => action !== 'no-op'))
}

export function canApprovePlan(plan: ReviewedPlan | undefined, now: number) {
  return Boolean(plan && plan.status === 'ready' && planDeadline(plan) > now)
}

export function activeConfiguration(catalog: TerraformConfigurations, boundId?: string | null) {
  if (!Array.isArray(catalog.configurations) || !catalog.configurations.every((option) =>
    typeof option?.id === 'string' && option.id && typeof option.label === 'string' && option.label)
    || new Set(catalog.configurations.map(({ id }) => id)).size !== catalog.configurations.length
    || catalog.configurations.length === 0) return undefined
  if (boundId !== undefined) {
    return boundId && catalog.active_configuration_id === boundId && catalog.configurations.length === 1
      && catalog.configurations[0].id === boundId ? boundId : undefined
  }
  return catalog.configurations.find(({ id }) => id === catalog.active_configuration_id)?.id
    ?? catalog.configurations.find(({ id }) => id === 'default')?.id
    ?? catalog.configurations[0].id
}

export function matchesConfigurationPlan(plan: TerraformConfigurationPlan, configurationId: string) {
  return Boolean(plan.plan_id && typeof plan.plan_id === 'string' && plan.configuration_id === configurationId
    && ['planning', 'ready', 'no_changes', 'failed'].includes(plan.status)
    && Array.isArray(plan.changes) && plan.changes.every((change) => typeof change?.address === 'string'
      && Array.isArray(change.actions) && change.actions.every((action) => typeof action === 'string'))
    && (plan.status !== 'no_changes' || !plan.changes.some(({ actions }) =>
      actions.some((action) => action === 'create' || action === 'update' || action === 'delete'))))
}

export function configurationChangeCounts(changes: TerraformPlanChange[]) {
  const counts = { create: 0, update: 0, delete: 0 }
  for (const { actions } of changes) {
    if (actions.includes('create')) counts.create++
    if (actions.includes('update')) counts.update++
    if (actions.includes('delete')) counts.delete++
  }
  return `생성 ${counts.create}개 · 수정 ${counts.update}개 · 삭제 ${counts.delete}개`
}
