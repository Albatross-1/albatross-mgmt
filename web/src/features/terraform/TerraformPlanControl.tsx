import { usePageVisible } from '../../observations/visibility' /* 계획 승인에 필요한 visibility 모듈을 불러온다 */
import { Dialog } from '../../components/Dialog' /* 계획 승인에 필요한 Dialog 모듈을 불러온다 */
import { Clock3, LoaderCircle } from 'lucide-react' /* 계획 승인에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 계획 승인에 필요한 React 기능을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { /* 계획 승인에 필요한 import { 모듈을 불러온다 */
  canRetryTerraformPlanRead, postTerraform, readTerraform, TerraformRequestError, /* canRetryTerraformPlanRead를 관련 항목에 포함한다 */
  terraformExecutionBlocked, terraformPlanInvalidated, /* terraformExecutionBlocked를 관련 항목에 포함한다 */
} from './terraformActionApi' /* 계획 승인의 처리 단계를 마친다 */
import type { TerraformConfigurationPlan, TerraformConfigurations, TerraformPlan, TerraformVariables } from './terraformPlanState' /* terraformPlanState에서 타입 정보만 가져온다 */
import { activeConfiguration, canApprovePlan, configurationChangeCounts, hasPlanChanges, matchesConfigurationPlan, /* 계획 승인에 필요한 import { activeConfiguration, canApprove 모듈을 불러온다 */
  planDeadline, planInput, terraformChangeLabels } from './terraformPlanState' /* 계획 마감 시각을 관련 항목에 포함한다 */
import type { TerraformRun } from './terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */
import { formatTime } from '../../utils/time' /* 계획 승인에 필요한 time 모듈을 불러온다 */
import { TerraformConfigurationSelect } from './TerraformConfigurationSelect' /* 계획 승인에 필요한 TerraformConfigurationSelect 모듈을 불러온다 */
import { OperationFeedback } from '../../components/OperationFeedback' /* 계획 승인에 필요한 OperationFeedback 모듈을 불러온다 */
import { operationGuidance } from '../../operationGuidance' /* 계획 승인에 필요한 operationGuidance 모듈을 불러온다 */
import type { OperationGuidance } from '../../operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */
import { useOperationToasts } from '../../shared/operationToasts' /* 계획 승인에 필요한 operationToasts 모듈을 불러온다 */

type Mode = 'configuration' | 'variables' /* 계획 승인에서 사용할 Mode 타입을 정의한다 */
type ReviewedPlan = TerraformPlan | TerraformConfigurationPlan /* 계획 승인에서 사용할 ReviewedPlan 타입을 정의한다 */

function requestMessage(error: unknown) { /* 오류를 받아 계획 승인의 requestMessage 작업을 처리한다 */
  if (error instanceof TerraformRequestError) { /* 오류 조건에 따라 계획 승인 처리를 나눈다 */
    if (error.status === 410) return '계획이 만료됐습니다. 계획을 다시 확인하세요.' /* error.status 조건에 해당하면 여기서 결과를 반환한다 */
    return error.message /* error.message를 호출부에 반환한다 */
  } /* requestMessage의 처리 범위를 닫는다 */
  return 'Terraform 응답을 불러오지 못했습니다. 다시 시도하세요.' /* 계획 승인 처리 결과를 호출부에 반환한다 */
} /* requestMessage의 처리 범위를 닫는다 */

export function TerraformPlanControl({ root, stack, active, block, variableEditing, onRun, onApplyPending, onPlanningChange, onBusyChange, onViewConsole, onExecutionBlocked, onTrigger, onReviewChange }: { /* 계획 승인의 TerraformPlanControl을 화면에 구성한다 */
  root: string; stack: ManagedStack; active: boolean; block?: OperationGuidance; variableEditing: boolean /* 루트 항목에 대응하는 값을 지정한다 */
  onRun: (run: TerraformRun) => void; onApplyPending: (pending: boolean) => void; onPlanningChange: (pending: boolean) => void /* onRun 호출에 필요한 인수를 정한다 */
  onBusyChange: (busy: boolean) => void; onViewConsole: () => void; onExecutionBlocked: () => void /* onBusyChange 호출에 필요한 인수를 정한다 */
  onTrigger: (open: () => void) => void; onReviewChange: (open: boolean) => void /* onTrigger 호출에 필요한 인수를 정한다 */
}) { /* TerraformPlanControl의 처리 단계를 마친다 */
  const visible = usePageVisible() /* 계획 승인에서 표시 여부를 관리할 훅을 호출한다 */
  const notify = useOperationToasts() /* 계획 승인에서 notify를 관리할 훅을 호출한다 */
  const enabled = !block /* 계획 승인의 사용 여부를 정한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const request = useRef<AbortController | null>(null) /* 렌더링 사이에 요청을 보관할 참조를 만든다 */
  const planVersion = useRef(0) /* 렌더링 사이에 계획 버전을 보관할 참조를 만든다 */
  const firstChoice = stack.vpc_mode === 'pending' /* 첫 적용을 승인할 때까지는 선택을 바꿀 수 있다 */
  const boundFolder = stack.vpc_mode === 'terraform' ? stack.configuration_id ?? null : undefined /* boundFolder 값을 결정할 조건을 비교한다 */
  const planOnOpen = useRef(false) /* 렌더링 사이에 planOnOpen을 보관할 참조를 만든다 */
  const [open, setOpen] = useState(false) /* 열림 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [attempt, setAttempt] = useState(0) /* attempt을 화면 상태로 두고 갱신 함수를 받는다 */
  const [mode, setMode] = useState<Mode>('configuration') /* 실행 모드를 화면 상태로 두고 갱신 함수를 받는다 */
  const [legacyOnly, setLegacyOnly] = useState(false) /* legacyOnly를 화면 상태로 두고 갱신 함수를 받는다 */
  const [catalog, setCatalog] = useState<TerraformConfigurations>() /* 카탈로그를 화면 상태로 두고 갱신 함수를 받는다 */
  const [selected, setSelected] = useState('') /* 선택한을 화면 상태로 두고 갱신 함수를 받는다 */
  const [configuration, setConfiguration] = useState<TerraformVariables>() /* 구성을 화면 상태로 두고 갱신 함수를 받는다 */
  const [draft, setDraft] = useState<Record<string, string>>({}) /* draft을 화면 상태로 두고 갱신 함수를 받는다 */
  const [plan, setPlan] = useState<ReviewedPlan>() /* 계획을 화면 상태로 두고 갱신 함수를 받는다 */
  const [expired, setExpired] = useState(false) /* expired를 화면 상태로 두고 갱신 함수를 받는다 */
  const [running, setRunning] = useState<'plan' | 'confirm'>() /* 실행 중인을 화면 상태로 두고 갱신 함수를 받는다 */
  const [loadError, setLoadError] = useState('') /* loadError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [planError, setPlanError] = useState('') /* 계획 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const pendingPlan = plan?.status === 'planning' ? plan.plan_id : undefined /* 대기 중인 계획 값을 결정할 조건을 비교한다 */
  const deadline = planDeadline(plan) /* planDeadline 호출 결과를 마감 시각 값으로 사용한다 */
  const unchangedPlanId = plan?.status === 'no_changes' ? plan.plan_id : undefined /* unchangedPlanId 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (unchangedPlanId) notify({ id: 'terraform-plan:' + unchangedPlanId, title: '인프라 변경 없음', /* unchangedPlanId 조건에 따라 계획 승인 처리를 나눈다 */
      subtitle: stack.display_name, status: 'success' }) /* subtitle 항목에 대응하는 값을 지정한다 */
  }, [notify, stack.display_name, unchangedPlanId]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const useCatalog = mode === 'configuration' /* useCatalog 값을 결정할 조건을 비교한다 */
  const planRoute = root + (useCatalog ? '/configuration-plans' : '/plans') /* 조건에 맞춰 계획 경로를 선택한다 */
  const busy = Boolean(running || pendingPlan) /* 작업 진행 여부 값을 결정할 조건을 비교한다 */
  const planning = running === 'plan' || Boolean(pendingPlan && !planError) /* planning 값을 결정할 조건을 비교한다 */

  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (!active && dialog.current?.open) dialog.current.close() /* 활성 조건이 성립하지 않는 경우를 처리한다 */
  }, [active]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    onBusyChange(active && busy) /* 계획 승인에서 onBusyChange를 호출한다 */
    return () => onBusyChange(false) /* 계획 승인 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, busy, onBusyChange]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    onPlanningChange(active && planning) /* 계획 승인에서 onPlanningChange를 호출한다 */
    return () => onPlanningChange(false) /* 계획 승인 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, planning, onPlanningChange]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => () => request.current?.abort(), []) /* 계획 승인 상태와 외부 동작을 동기화한다 */

  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (!open || !active) return /* 열림 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 계획 승인 요청을 취소할 제어 객체를 만든다 */
    async function load() { /* 계획 승인에서 load 작업을 처리한다 */
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) /* any 호출 결과를 신호 값으로 사용한다 */
      try { /* 계획 승인 작업 중 발생할 예외를 이 범위에서 처리한다 */
        if (useCatalog) { /* useCatalog 조건에 따라 계획 승인 처리를 나눈다 */
          const result = await readTerraform<TerraformConfigurations>(root + '/configurations', { signal }) /* 비동기 작업을 마친 뒤 결과를 받는다 */
          if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
          if (firstChoice && result.configurations?.length === 0) { /* 폴더가 없는 경우와 목록 조회 오류를 구분한다 */
            setLoadError('선택할 폴더가 없습니다. 관리 VM의 terraform/ 아래에 구성 폴더를 추가하세요.') /* 준비 방법을 안내한다 */
            return /* 잘못된 폴더로 계획하지 않는다 */
          } /* 미등록 폴더 안내를 마친다 */
          const current = activeConfiguration(result, boundFolder, firstChoice) /* 연결된 스택만 기존 구성을 불러온다 */
          if (!current && boundFolder !== undefined) { /* 현재 값이 있는지 확인한다 */
            setLoadError('연결한 Terraform 폴더를 찾을 수 없습니다. 폴더 이름과 구성 파일을 확인하세요.') /* LoadError을 새 상태로 갱신한다 */
            return /* 계획 승인 처리를 여기서 끝낸다 */
          } /* load의 처리 범위를 닫는다 */
          if (current === undefined) throw new Error('Invalid configuration list') /* 현재 조건이 성립하지 않는 경우를 처리한다 */
          setCatalog(result) /* 카탈로그를 새 상태로 갱신한다 */
          setSelected(current) /* 선택한을 새 상태로 갱신한다 */
        } else { /* 계획 승인에서 앞 조건에 해당하지 않는 경우를 처리한다 */
          const result = await readTerraform<TerraformVariables>(root + '/variables', { signal }) /* 비동기 작업을 마친 뒤 결과를 받는다 */
          if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
          if (!result.revision || !Array.isArray(result.variables)) throw new Error('Invalid variables response') /* result.revision 조건이 성립하지 않는 경우를 처리한다 */
          setConfiguration(result) /* 구성을 새 상태로 갱신한다 */
          setDraft(Object.fromEntries(result.variables.map(({ name, value }) => [name, String(value)]))) /* Draft을 새 상태로 갱신한다 */
        } /* load의 처리 범위를 닫는다 */
      } catch (error) { /* 계획 승인에서 처리 중 발생한 오류를 받아 처리한다 */
        if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        if (useCatalog && variableEditing && error instanceof TerraformRequestError && [404, 405].includes(error.status)) { /* useCatalog 조건에 따라 계획 승인 처리를 나눈다 */
          setLegacyOnly(true) /* LegacyOnly를 새 상태로 갱신한다 */
          setMode('variables') /* 실행 모드를 새 상태로 갱신한다 */
        } else setLoadError(requestMessage(error)) /* 계획 승인에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      } /* load의 처리 범위를 닫는다 */
    } /* load의 처리 범위를 닫는다 */
    void load() /* 계획 승인 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => controller.abort() /* 이전 계획 승인 요청을 중단한다 */
  }, [active, attempt, open, root, useCatalog, variableEditing, boundFolder, firstChoice]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (!visible || !open || !active || !pendingPlan) return /* 표시 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 계획 승인 요청을 취소할 제어 객체를 만든다 */
    const requestedId = pendingPlan /* 계획 승인의 요청 ID를 정한다 */
    const version = planVersion.current /* 계획 승인의 버전을 정한다 */
    let timer: number | undefined /* let을 TerraformPlanControl 처리에 사용한다 */
    let pollAgain = true /* pollAgain을 참으로 설정한다 */
    async function poll() { /* 계획 승인에서 poll 작업을 처리한다 */
      try { /* 계획 승인 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const result = await readTerraform<ReviewedPlan>(planRoute + '/' + encodeURIComponent(requestedId), { /* 비동기 작업을 마친 뒤 결과를 받는다 */
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
        }) /* poll의 처리 범위를 닫는다 */
        if (controller.signal.aborted || version !== planVersion.current) return /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        if (result.plan_id !== requestedId || (useCatalog /* result.plan_id 값이 비교 기준과 일치하는지 확인한다 */
          && (!('configuration_id' in result) || !matchesConfigurationPlan(result, selected)))) { /* 계획 승인 조건도 함께 만족해야 한다 */
          pollAgain = false /* pollAgain을 거짓으로 설정한다 */
          setPlan(undefined) /* 계획을 새 상태로 갱신한다 */
          setPlanError('선택한 구성의 계획을 확인할 수 없습니다. 계획을 다시 확인하세요.') /* 계획 오류를 새 상태로 갱신한다 */
          return /* 계획 승인 처리를 여기서 끝낸다 */
        } /* poll의 처리 범위를 닫는다 */
        setPlan(result) /* 계획을 새 상태로 갱신한다 */
        setPlanError('') /* 계획 오류를 새 상태로 갱신한다 */
        pollAgain = result.status === 'planning' /* pollAgain 값을 결정할 조건을 비교한다 */
      } catch (error) { /* 계획 승인에서 처리 중 발생한 오류를 받아 처리한다 */
        if (controller.signal.aborted || version !== planVersion.current) return /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        setPlanError(requestMessage(error)) /* 계획 오류를 새 상태로 갱신한다 */
        if (!canRetryTerraformPlanRead(error)) { /* canRetryTerraformPlanRead 조건이 성립하지 않는 경우를 처리한다 */
          setPlan(undefined) /* 계획을 새 상태로 갱신한다 */
          pollAgain = false /* pollAgain을 거짓으로 설정한다 */
        } /* poll의 처리 범위를 닫는다 */
      } finally { /* 계획 승인 성공 여부와 관계없이 마무리한다 */
        if (!controller.signal.aborted && version === planVersion.current && pollAgain) timer = window.setTimeout(poll, 1000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* poll의 처리 범위를 닫는다 */
    } /* poll의 처리 범위를 닫는다 */
    timer = window.setTimeout(poll, 500) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 계획 승인 예약을 취소해 중복 실행을 막는다 */
  }, [visible, active, open, pendingPlan, planRoute, selected, useCatalog]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (!Number.isFinite(deadline)) return /* Number.isFinite 조건이 성립하지 않는 경우를 처리한다 */
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now())) /* 현재 시점을 타이머 값으로 기록한다 */
    return () => window.clearTimeout(timer) /* 기존 계획 승인 예약을 취소해 중복 실행을 막는다 */
  }, [deadline]) /* 계획 승인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function discard() { /* 계획 승인에서 discard 작업을 처리한다 */
    planVersion.current++ /* 계획 버전을 discard 처리에 사용한다 */
    request.current?.abort() /* 이전 계획 승인 요청을 중단한다 */
    request.current = null /* request.current 값이 아직 없음을 나타낸다 */
    setRunning(undefined) /* 실행 중인을 새 상태로 갱신한다 */
    setPlan(undefined) /* 계획을 새 상태로 갱신한다 */
    setPlanError('') /* 계획 오류를 새 상태로 갱신한다 */
    setExpired(false) /* Expired를 새 상태로 갱신한다 */
  } /* discard의 처리 범위를 닫는다 */

  function resetConfiguration() { /* 계획 승인에서 구성을 초기화한다 */
    discard() /* 계획 승인에서 discard를 호출한다 */
    setCatalog(undefined) /* 카탈로그를 새 상태로 갱신한다 */
    setSelected('') /* 선택한을 새 상태로 갱신한다 */
    setConfiguration(undefined) /* 구성을 새 상태로 갱신한다 */
    setDraft({}) /* Draft을 새 상태로 갱신한다 */
    setLoadError('') /* LoadError을 새 상태로 갱신한다 */
    setAttempt((previous) => previous + 1) /* Attempt을 새 상태로 갱신한다 */
  } /* resetConfiguration의 처리 범위를 닫는다 */

  async function execute(stage: 'plan' | 'confirm', action: (signal: AbortSignal) => Promise<void>) { /* stage, 작업을 받아 계획 승인의 execute 작업을 처리한다 */
    if (!active || !open || !enabled || busy || request.current) return /* 활성 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 계획 승인 요청을 취소할 제어 객체를 만든다 */
    request.current = controller /* 계획 승인의 request.current을 정한다 */
    setRunning(stage) /* 실행 중인을 새 상태로 갱신한다 */
    setPlanError('') /* 계획 오류를 새 상태로 갱신한다 */
    if (stage === 'confirm') onApplyPending(true) /* stage 값이 비교 기준과 일치하는지 확인한다 */
    try { /* 계획 승인 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await action(AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])) /* 계획 승인에서 action을 호출한다 */
    } catch (error) { /* 계획 승인에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        if (terraformPlanInvalidated(error)) setPlan(undefined) /* terraformPlanInvalidated 값이 있는지 확인한다 */
        if (terraformExecutionBlocked(error)) onExecutionBlocked() /* terraformExecutionBlocked 조건에 따라 계획 승인 처리를 나눈다 */
        if (!useCatalog && error instanceof TerraformRequestError && error.code === 'revision_conflict') { /* useCatalog 값이 비교 기준과 일치하는지 확인한다 */
          setConfiguration(undefined) /* 구성을 새 상태로 갱신한다 */
          setLoadError(requestMessage(error)) /* LoadError을 새 상태로 갱신한다 */
        } else setPlanError(requestMessage(error)) /* 계획 승인에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      } /* execute의 처리 범위를 닫는다 */
    } finally { /* 계획 승인 성공 여부와 관계없이 마무리한다 */
      if (stage === 'confirm') onApplyPending(false) /* stage 값이 비교 기준과 일치하는지 확인한다 */
      if (request.current === controller) { /* request.current 값이 비교 기준과 일치하는지 확인한다 */
        request.current = null /* request.current 값이 아직 없음을 나타낸다 */
        setRunning(undefined) /* 실행 중인을 새 상태로 갱신한다 */
      } /* execute의 처리 범위를 닫는다 */
    } /* execute의 처리 범위를 닫는다 */
  } /* execute의 처리 범위를 닫는다 */

  const values = configuration && planInput(configuration.variables, draft) /* 값 목록 값을 결정할 조건을 비교한다 */
  const configurationInput = catalog?.configurations.some(({ id }) => id === selected) ? { configuration_id: selected } : undefined /* 구성 입력 조건을 만족하는 항목을 찾는다 */
  const variableInput = configuration?.variables.length && values ? { revision: configuration.revision, values } : undefined /* 변수 입력 값을 결정할 조건을 비교한다 */
  const input = useCatalog ? configurationInput : variableInput /* 계획 승인에서 입력을 관리할 훅을 호출한다 */

  function preparePlan() { /* 계획 승인에서 계획을 준비한다 */
    if (!input || !enabled || busy || request.current) return /* 입력 조건이 성립하지 않는 경우를 처리한다 */
    const version = ++planVersion.current /* 계획 승인의 버전을 정한다 */
    setPlan(undefined) /* 계획을 새 상태로 갱신한다 */
    setExpired(false) /* Expired를 새 상태로 갱신한다 */
    void execute('plan', async (signal) => { /* 계획 승인의 SQL과 인수를 DB에 전달한다 */
      const result = await postTerraform<ReviewedPlan>(planRoute, input, signal) /* 비동기 작업을 마친 뒤 결과를 받는다 */
      if (signal.aborted || planVersion.current !== version) return /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      if (useCatalog && (!('configuration_id' in result) || !matchesConfigurationPlan(result, selected))) { /* useCatalog 조건에 따라 계획 승인 처리를 나눈다 */
        throw new Error('Mismatched configuration plan') /* 계획 승인 오류를 호출한 곳에 전달한다 */
      } /* preparePlan의 처리 범위를 닫는다 */
      setPlan(result) /* 계획을 새 상태로 갱신한다 */
    }) /* preparePlan의 처리 범위를 닫는다 */
  } /* preparePlan의 처리 범위를 닫는다 */

  // Only an explicit click requests a plan. Remounts, polling and retries never approve one.
  useEffect(() => { /* 계획 승인 상태와 외부 동작을 동기화한다 */
    if (!planOnOpen.current || !open || !active || !visible || !enabled || busy || request.current /* planOnOpen.current 조건이 성립하지 않는 경우를 처리한다 */
        || !boundFolder || selected !== boundFolder || !configurationInput) return /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    planOnOpen.current = false /* planOnOpen.current을 거짓으로 설정한다 */
    preparePlan() /* 계획 승인에서 preparePlan을 호출한다 */
  }) /* TerraformPlanControl의 처리 범위를 닫는다 */

  function approve() { /* 계획 승인에서 approve 작업을 처리한다 */
    if (!plan || expired || !canApprovePlan(plan, Date.now())) return /* 계획 조건이 성립하지 않는 경우를 처리한다 */
    if (useCatalog && (!('configuration_id' in plan) || plan.configuration_id !== selected)) return /* useCatalog 값이 비교 기준과 일치하는지 확인한다 */
    void execute('confirm', async (signal) => { /* 계획 승인의 SQL과 인수를 DB에 전달한다 */
      const run = await postTerraform<TerraformRun>(planRoute + '/' + encodeURIComponent(plan.plan_id) + '/confirm', {}, signal) /* 비동기 작업을 마친 뒤 실행을 받는다 */
      if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      if (!run.run_id || run.stack_id !== stack.stack_id) throw new Error('Mismatched apply response') /* 계획 승인의 스택 식별자 조건을 검사한다 */
      onRun(run) /* 계획 승인에서 onRun을 호출한다 */
      dialog.current?.close() /* 대화상자를 approve 처리에 사용한다 */
    }) /* approve의 처리 범위를 닫는다 */
  } /* approve의 처리 범위를 닫는다 */

  const canApprove = !expired && canApprovePlan(plan, Date.now()) /* 현재 시점을 canApprove 값으로 기록한다 */
  const failed = plan?.status === 'failed' /* 실패 값을 결정할 조건을 비교한다 */
  const blocksApply = failed && plan.error === 'apply_destructive' /* blocksApply 값을 결정할 조건을 비교한다 */
  const blockedChanges = blocksApply && 'configuration_id' in plan && Array.isArray(plan.blocked_changes) ? plan.blocked_changes : [] /* blockedChanges 값을 결정할 조건을 비교한다 */
  const planFailure = failed && !blocksApply ? operationGuidance(plan.error, undefined, undefined, { /* 계획 실패 값을 결정할 조건을 비교한다 */
    reason: '계획을 만들지 못했습니다.', /* 사유 값에 표시할 문구를 연결한다 */
    next: '인프라 콘솔 로그에서 원인을 확인한 뒤 다시 시도하세요.', /* 다음 값에 표시할 문구를 연결한다 */
  }) : undefined /* TerraformPlanControl의 처리 단계를 마친다 */
  const loaded = useCatalog ? catalog : configuration /* 계획 승인에서 loaded를 관리할 훅을 호출한다 */
  const waiting = !loaded && !loadError || running === 'plan' || Boolean(pendingPlan) /* waiting 값을 결정할 조건을 비교한다 */
  const dismissBlocked = Boolean(running || pendingPlan && !planError) /* dismissBlocked 값을 결정할 조건을 비교한다 */

  return <>{/* 계획 승인에 표시할 요소를 반환한다 */}
    <button type="button" className="btn btn-solid ops-button" aria-haspopup="dialog" onClick={() => onTrigger(() => { /* 계획 승인 작업 버튼을 화면에 배치한다 */
      if (request.current || !dialog.current || dialog.current.open) return /* request.current 조건에 따라 계획 승인 처리를 나눈다 */
      setMode('configuration') /* 실행 모드를 새 상태로 갱신한다 */
      setLegacyOnly(false) /* LegacyOnly를 새 상태로 갱신한다 */
      resetConfiguration() /* 계획 승인에서 resetConfiguration을 호출한다 */
      planOnOpen.current = Boolean(boundFolder) /* Boolean 호출 결과를 planOnOpen.current 값으로 사용한다 */
      setOpen(true) /* 열림 여부를 새 상태로 갱신한다 */
      onReviewChange(true) /* 계획 승인에서 onReviewChange를 호출한다 */
      dialog.current.showModal() /* 계획 승인에서 showModal을 호출한다 */
    })}>인프라 구성</button>{/* TerraformPlanControl의 처리 단계를 마친다 */}
    <Dialog ref={dialog} className="console-terraform-dialog" aria-labelledby="terraform-plan-title" /* 계획 승인에서 Dialog을 렌더링한다 */
      dismissBlocked={dismissBlocked} /* dismissBlocked를 하위 컴포넌트에 전달한다 */
      onClose={() => { planOnOpen.current = false; onReviewChange(false); setOpen(false); discard() }}>{/* onClose를 하위 컴포넌트에 전달한다 */}
      <h3 id="terraform-plan-title">인프라 구성 계획</h3>{/* ‘인프라 구성 계획’ 항목 제목을 표시한다 */}
      <p><strong>{stack.display_name}</strong> · {boundFolder ?? stack.project} · {stack.region}</p>{/* stack.display_name를 문단에 표시한다 */}
      {useCatalog && !boundFolder && catalog && <TerraformConfigurationSelect requireSelection={firstChoice} configurations={catalog.configurations} value={selected} /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
        disabled={busy} onChange={(id) => { /* 계획 승인에서 조작을 막을 조건을 지정한다 */
          discard() /* 계획 승인에서 discard를 호출한다 */
          setSelected(id) /* 선택한을 새 상태로 갱신한다 */
        }} />}{/* TerraformPlanControl의 처리 범위를 닫는다 */}
      {!useCatalog && configuration && <div className="console-plan-variables">{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        {configuration.variables.length ? configuration.variables.map((variable, index) => { /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          const field = `terraform-variable-${index}` /* field를 현재 값에 맞춰 구성한다 */
          return <div key={variable.name}>{/* 계획 승인 영역을 배치한다 */}
            <label htmlFor={field}>{variable.label}</label>{/* 계획 승인 입력 안내를 배치한다 */}
            <input id={field} type="number" inputMode="numeric" step="1" min={variable.minimum} max={variable.maximum} /* 계획 승인 입력란을 배치한다 */
              disabled={busy} value={draft[variable.name] ?? ''} aria-describedby={`${field}-bounds`} /* 계획 승인에서 조작을 막을 조건을 지정한다 */
              onChange={(event) => { /* 계획 승인에서 입력값이 바뀔 때 상태를 갱신한다 */
                const value = event.currentTarget.value /* 계획 승인의 값을 정한다 */
                discard() /* 계획 승인에서 discard를 호출한다 */
                setDraft((previous) => ({ ...previous, [variable.name]: value })) /* Draft을 새 상태로 갱신한다 */
              }} />{/* TerraformPlanControl의 처리 범위를 닫는다 */}
            <small id={`${field}-bounds`}>{variable.minimum}~{variable.maximum} · 현재 {variable.value}</small>{/* variable.minimum을 보조 설명에 표시한다 */}
          </div> /* 계획 승인 영역을 닫는다 */
        }) : <p>변경할 수 있는 변수가 없습니다.</p>}{/* TerraformPlanControl의 처리 단계를 마친다 */}
        {configuration.variables.length > 0 && !values && <p role="status">허용 범위 안에서 정수를 입력하세요.</p>}{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
      </div>}{/* 계획 승인 영역을 닫는다 */}
      {waiting && <div className="console-destroy-loader" role="status" /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
        aria-label={loaded ? '계획을 만드는 중' : useCatalog ? '구성을 불러오는 중' : '변수를 불러오는 중'}>{/* 계획 승인에서 보조 기기가 읽을 이름을 지정한다 */}
        <LoaderCircle size={30} aria-hidden="true" />{/* 계획 승인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      </div>}{/* 계획 승인 영역을 닫는다 */}
      {loadError && <p className="console-destroy-state is-error" role="alert">{loadError}</p>}{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
      {planError && <p className="console-destroy-state is-error" role="alert">{planError}</p>}{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
      {blocksApply && <p className="console-destroy-state is-error" role="alert">{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        {blockedChanges.length /* blockedChanges을 TerraformPlanControl 처리에 사용한다 */
          ? '아래 리소스 변경 때문에 이 계획을 적용할 수 없습니다. Terraform 파일과 기존 인프라를 확인하세요.' /* 계획 승인 조건이 참일 때 사용할 값을 정한다 */
          : '삭제·교체·가져오기 또는 리소스 이동이 포함된 계획은 이 화면에서 적용할 수 없습니다. 실행 콘솔에서 변경을 확인하세요.'}{/* 계획 승인 조건이 거짓일 때 사용할 값을 정한다 */}
      </p>}{/* 계획 승인 문단을 닫는다 */}
      {blockedChanges.length > 0 && <ul className="console-plan-changes" aria-label="적용을 막은 리소스 변경" tabIndex={0}>{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        {blockedChanges.map(({ address, action }, index) => <li key={address + ':' + index}>{/* blockedChanges을 순서대로 화면에 표시한다 */}
          <code>{address}</code><span>{terraformChangeLabels[action] ?? terraformChangeLabels.unsupported}</span>{/* 주소를 코드 표시에 표시한다 */}
        </li>)}{/* 계획 승인 목록 항목을 닫는다 */}
      </ul>}{/* 계획 승인 목록을 닫는다 */}
      {plan?.status === 'no_changes' && <div className="console-destroy-result" role="status">{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        <p><strong>변경 없음</strong></p>{/* ‘변경 없음’ 문단을 표시한다 */}
        <p>{configurationChangeCounts(plan.changes)}</p>{/* 계획 승인 문단을 배치한다 */}
      </div>}{/* 계획 승인 영역을 닫는다 */}
      {plan?.status === 'ready' && <div className="console-destroy-result">{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        {'configuration_id' in plan && plan.persistent_bucket && <p>
          전용 백업 S3 <code>{plan.persistent_bucket}</code> · {plan.persistent_import ? '기존 버킷 가져오기' : '별도 Terraform 상태로 관리'}.
          인프라 삭제 후에도 보존됩니다.
        </p>}
        {'configuration_id' in plan && plan.telegram_sync === true && /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          <p>승인하면 이 계정과 리전의 SSM에 Telegram 설정을 저장합니다. 기존 값이 다르면 갱신하며 같은 경로를 쓰는 스택이 이 설정을 공유합니다.</p>}{/* 계획 승인 문단을 배치한다 */}
        {hasPlanChanges(plan) ? <ul className="console-plan-changes" aria-label="예정된 리소스 변경" tabIndex={0}>{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
          {plan.changes.map(({ address, actions }, index) => <li key={`${address}:${index}`}>{/* plan.changes을 순서대로 화면에 표시한다 */}
            <code>{address}</code><span>{actions.map((action) => terraformChangeLabels[action] ?? action).join(' · ')}</span>{/* 주소를 코드 표시에 표시한다 */}
          </li>)}{/* 계획 승인 목록 항목을 닫는다 */}
        </ul> : !useCatalog && <p role="status">변경할 AWS 리소스가 없습니다. 승인한 변수 값은 적용이 성공한 뒤 저장됩니다.</p>}{/* 계획 승인 목록을 닫는다 */}
        <p className="console-destroy-state">{configurationChangeCounts(plan.changes)}</p>{/* 계획 승인 문단을 배치한다 */}
        {(boundFolder || firstChoice) && 'output_change_count' in plan && Boolean(plan.output_change_count) && /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          <p>Terraform 출력 변경 {plan.output_change_count}개</p>}{/* 계획 승인 문단을 배치한다 */}
        {expired ? <p className="console-destroy-state is-error" role="alert">계획이 만료됐습니다. 계획을 다시 확인하세요.</p> /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          : Number.isFinite(deadline) ? <p className="console-destroy-state"><Clock3 size={16} aria-hidden="true" />{/* 계획 승인 조건이 거짓일 때 사용할 값을 정한다 */}
            <span>계획 만료 <time dateTime={plan.expires_at ?? undefined}>{formatTime(deadline)} KST</time></span></p> /* ‘계획 만료’ 문구를 표시한다 */
            : <p className="console-destroy-state is-error" role="alert">계획의 만료 시각을 확인할 수 없습니다.</p>}{/* 계획 승인 조건이 거짓일 때 사용할 값을 정한다 */}
      </div>}{/* 계획 승인 영역을 닫는다 */}
      <OperationFeedback action="인프라 구성" guidance={busy ? undefined : block ?? planFailure} />{/* 계획 승인에서 OperationFeedback을 렌더링한다 */}
      <div className="inventory-actions">{/* 계획 승인 영역을 배치한다 */}
        <button type="button" className="btn btn-outline ops-button" autoFocus disabled={dismissBlocked} onClick={() => dialog.current?.close()}>닫기</button>{/* ‘닫기’ 버튼을 표시한다 */}
        {!legacyOnly && variableEditing && <button type="button" className="btn btn-text ops-button" disabled={busy} /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          onClick={() => { resetConfiguration(); setMode(useCatalog ? 'variables' : 'configuration') }}>{/* 계획 승인에서 클릭할 때 처리할 작업을 연결한다 */}
          {useCatalog ? '변수 편집' : '구성 선택'}{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        </button>}{/* 계획 승인 버튼을 닫는다 */}
        {(loadError || planError && useCatalog || !useCatalog && configuration) && <button type="button" className="btn btn-outline ops-button" disabled={busy} /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          onClick={resetConfiguration}>{useCatalog ? '구성 다시 불러오기' : '변수 다시 불러오기'}</button>}{/* 계획 승인에서 클릭할 때 처리할 작업을 연결한다 */}
        {plan?.status === 'no_changes' && <button type="button" className="btn btn-text ops-button" disabled={busy} /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          onClick={() => { dialog.current?.close(); onViewConsole() }}>실행 콘솔 보기</button>}{/* 계획 승인에서 클릭할 때 처리할 작업을 연결한다 */}
        {(!boundFolder || !busy) && (useCatalog ? catalog : configuration?.variables.length) && <button type="button" className="btn btn-outline ops-button" /* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */
          disabled={!input || !enabled || busy} onClick={preparePlan}>{boundFolder && plan ? '계획 다시 확인' : '계획 확인'}</button>}{/* 계획 승인에서 조작을 막을 조건을 지정한다 */}
        {canApprove && <button type="button" className="btn btn-solid ops-button" disabled={!enabled || busy} onClick={approve}>{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
          {running === 'confirm' ? '승인 중' : '승인하고 적용'}{/* 표시 조건에 맞는 계획 승인 내용만 렌더링한다 */}
        </button>}{/* 계획 승인 버튼을 닫는다 */}
      </div>{/* 계획 승인 영역을 닫는다 */}
    </Dialog>{/* 계획 승인 Dialog을 닫는다 */}
  </> /* 계획 승인에서 여러 요소를 추가 태그 없이 묶는다 */
} /* TerraformPlanControl의 처리 범위를 닫는다 */
