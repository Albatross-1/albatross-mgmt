export type TerraformVariable = { name: string; label: string; type: 'integer'; value: number; minimum: number; maximum: number } /* 계획 검토에서 사용할 TerraformVariable 타입을 정의한다 */
export type TerraformVariables = { revision: string; variables: TerraformVariable[] } /* 계획 검토에서 사용할 TerraformVariables 타입을 정의한다 */
export type TerraformPlanChange = { address: string; actions: string[] } /* 계획 검토에서 사용할 TerraformPlanChange 타입을 정의한다 */
export type TerraformPlan = { /* 계획 검토에서 사용할 TerraformPlan 타입을 정의한다 */
  plan_id: string /* 계획 ID 항목에 대응하는 값을 지정한다 */
  status: 'planning' | 'ready' | 'failed' /* 상태 항목에 대응하는 값을 지정한다 */
  changes: TerraformPlanChange[] /* 변경 목록 항목에 대응하는 값을 지정한다 */
  expires_at?: string | null /* 만료 시각 항목에 대응하는 값을 지정한다 */
  error?: string | null /* 오류 항목에 대응하는 값을 지정한다 */
} /* TerraformPlan의 처리 범위를 닫는다 */

type Configuration = { id: string; label: string } /* 계획 검토에서 사용할 Configuration 타입을 정의한다 */
export type TerraformConfigurations = { configurations: Configuration[]; active_configuration_id: string | null } /* 계획 검토에서 사용할 TerraformConfigurations 타입을 정의한다 */
export type TerraformConfigurationPlan = Omit<TerraformPlan, 'status'> & { /* 계획 검토에서 사용할 TerraformConfigurationPlan 타입을 정의한다 */
  configuration_id: string /* 구성 ID 항목에 대응하는 값을 지정한다 */
  status: TerraformPlan['status'] | 'no_changes' /* 상태 항목에 대응하는 값을 지정한다 */
  output_change_count?: number /* 출력 변경 개수 항목에 대응하는 값을 지정한다 */
  persistent_bucket?: string | null
  persistent_import?: boolean
  telegram_sync?: boolean /* telegram_sync 항목에 대응하는 값을 지정한다 */
  blocked_changes?: { address: string; action: string }[] /* blocked_changes 항목에 대응하는 값을 지정한다 */
} /* TerraformConfigurationPlan의 처리 범위를 닫는다 */
type ReviewedPlan = TerraformPlan | TerraformConfigurationPlan /* 계획 검토에서 사용할 ReviewedPlan 타입을 정의한다 */

export const terraformChangeLabels: Record<string, string> = { /* 계획 검토의 Terraform 변경 라벨 목록을 정한다 */
  create: '생성', update: '수정', delete: '삭제', read: '조회', 'no-op': '변경 없음', /* create 값에 표시할 문구를 연결한다 */
  replace: '교체', move: '이동', import: '가져오기', unsupported: '지원되지 않는 변경', /* replace 값에 표시할 문구를 연결한다 */
} /* 계획 검토의 처리 범위를 닫는다 */

export function planInput(variables: TerraformVariable[], draft: Record<string, string>) { /* 변수 목록, draft을 받아 계획 검토의 planInput 작업을 처리한다 */
  const pairs: [string, number][] = [] /* pairs 항목을 모을 빈 공간을 준비한다 */
  for (const variable of variables) { /* 계획 검토에서 변수를 하나씩 처리한다 */
    const text = draft[variable.name]?.trim() ?? '' /* 계획 검토의 문자열을 정한다 */
    if (!/^-?\d+$/.test(text)) return undefined /* 계획 검토 값이 있는지 확인한다 */
    const value = Number(text) /* Number 호출 결과를 값 값으로 사용한다 */
    if (!Number.isSafeInteger(value) || value < variable.minimum || value > variable.maximum) return undefined /* Number.isSafeInteger 값이 있는지 확인한다 */
    pairs.push([variable.name, value]) /* pairs에 항목을 추가한다 */
  } /* planInput의 처리 범위를 닫는다 */
  return Object.fromEntries(pairs) /* fromEntries 호출 결과를 반환한다 */
} /* planInput의 처리 범위를 닫는다 */

export function planDeadline(plan?: ReviewedPlan) { /* 계획을 받아 계획 검토의 planDeadline 작업을 처리한다 */
  return plan?.expires_at ? Date.parse(plan.expires_at) : NaN /* 계획 검토 처리 결과를 호출부에 반환한다 */
} /* planDeadline의 처리 범위를 닫는다 */

export function hasPlanChanges(plan: Pick<TerraformPlan, 'changes'>) { /* 계획 검토에서 plan_changes 조건을 확인한다 */
  return plan.changes.some(({ actions }) => actions.some((action) => action !== 'no-op')) /* some 호출 결과를 반환한다 */
} /* hasPlanChanges의 처리 범위를 닫는다 */

export function canApprovePlan(plan: ReviewedPlan | undefined, now: number) { /* 계획 검토에서 approve_plan 조건을 확인한다 */
  return Boolean(plan && plan.status === 'ready' && planDeadline(plan) > now) /* Boolean 호출 결과를 반환한다 */
} /* canApprovePlan의 처리 범위를 닫는다 */

export function activeConfiguration(catalog: TerraformConfigurations, boundId?: string | null, pending = false) { /* 카탈로그, boundId를 받아 계획 검토의 activeConfiguration 작업을 처리한다 */
  if (!Array.isArray(catalog.configurations) || !catalog.configurations.every((option) => /* Array.isArray 조건이 성립하지 않는 경우를 처리한다 */
    typeof option?.id === 'string' && option.id && typeof option.label === 'string' && option.label) /* 계획 검토 값과 기대값을 비교한다 */
    || new Set(catalog.configurations.map(({ id }) => id)).size !== catalog.configurations.length /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    || catalog.configurations.length === 0) return undefined /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  if (pending) return catalog.active_configuration_id === null ? '' : undefined /* 미구성 스택은 첫 폴더를 자동 선택하지 않는다 */
  if (boundId !== undefined) { /* boundId 값이 있는지 확인한다 */
    return boundId && catalog.active_configuration_id === boundId && catalog.configurations.length === 1 /* 계획 검토의 조건 충족 여부를 반환한다 */
      && catalog.configurations[0].id === boundId ? boundId : undefined /* catalog.configurations 값이 있는지 확인한다 */
  } /* activeConfiguration의 처리 범위를 닫는다 */
  return catalog.configurations.find(({ id }) => id === catalog.active_configuration_id)?.id /* find 호출 결과를 반환한다 */
    ?? catalog.configurations.find(({ id }) => id === 'default')?.id /* 계획 검토 조건이 참일 때 사용할 값을 정한다 */
    ?? catalog.configurations[0].id /* 계획 검토 조건이 참일 때 사용할 값을 정한다 */
} /* activeConfiguration의 처리 범위를 닫는다 */

export function matchesConfigurationPlan(plan: TerraformConfigurationPlan, configurationId: string) { /* 계획 검토에서 configuration_plan 조건을 확인한다 */
  return Boolean(plan.plan_id && typeof plan.plan_id === 'string' && plan.configuration_id === configurationId /* Boolean 호출 결과를 반환한다 */
    && ['planning', 'ready', 'no_changes', 'failed'].includes(plan.status) /* planning 조건도 함께 만족해야 한다 */
    && Array.isArray(plan.changes) && plan.changes.every((change) => typeof change?.address === 'string' /* Array.isArray 조건도 함께 만족해야 한다 */
      && Array.isArray(change.actions) && change.actions.every((action) => typeof action === 'string')) /* Array.isArray 조건도 함께 만족해야 한다 */
    && (plan.status !== 'no_changes' || !plan.changes.some(({ actions }) => /* plan.status 조건도 함께 만족해야 한다 */
      actions.some((action) => action === 'create' || action === 'update' || action === 'delete')))) /* 계획 검토에서 some를 호출한다 */
} /* matchesConfigurationPlan의 처리 범위를 닫는다 */

export function configurationChangeCounts(changes: TerraformPlanChange[]) { /* 변경 목록을 받아 계획 검토의 configurationChangeCounts 작업을 처리한다 */
  const counts = { create: 0, update: 0, delete: 0 } /* 계획 검토의 집계를 정한다 */
  for (const { actions } of changes) { /* 계획 검토에서 { actions }를 하나씩 처리한다 */
    if (actions.includes('create')) counts.create++ /* actions.includes 조건에 따라 계획 검토 처리를 나눈다 */
    if (actions.includes('update')) counts.update++ /* actions.includes 조건에 따라 계획 검토 처리를 나눈다 */
    if (actions.includes('delete')) counts.delete++ /* actions.includes 조건에 따라 계획 검토 처리를 나눈다 */
  } /* configurationChangeCounts의 처리 범위를 닫는다 */
  return `생성 ${counts.create}개 · 수정 ${counts.update}개 · 삭제 ${counts.delete}개` /* 계획 검토 처리 결과를 호출부에 반환한다 */
} /* configurationChangeCounts의 처리 범위를 닫는다 */
