import { usePageVisible } from '../../observations/visibility' /* 인프라 작업에 필요한 visibility 모듈을 불러온다 */
import { ConfirmDialog } from '../../components/Dialog' /* 인프라 작업에 필요한 Dialog 모듈을 불러온다 */
import { useCallback, useEffect, useId, useRef, useState } from 'react' /* 인프라 작업에 필요한 React 기능을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { OperationFeedback } from '../../components/OperationFeedback' /* 인프라 작업에 필요한 OperationFeedback 모듈을 불러온다 */
import { operationGuidance } from '../../operationGuidance' /* 인프라 작업에 필요한 operationGuidance 모듈을 불러온다 */
import type { OperationGuidance } from '../../operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */
import { postTerraform as post, readTerraform as read, TerraformRequestError } from './terraformActionApi' /* 인프라 작업에 필요한 terraformActionApi 모듈을 불러온다 */
import { TerraformPlanControl } from './TerraformPlanControl' /* 인프라 작업에 필요한 TerraformPlanControl 모듈을 불러온다 */
import type { TerraformRun } from './terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */
import { terraformRunActive } from './terraformProgressState' /* 인프라 작업에 필요한 terraformProgressState 모듈을 불러온다 */
import type { TerraformAction } from '../../shared/operationJobNotices' /* operationJobNotices에서 타입 정보만 가져온다 */
import { destroyBackupErrors, failedDestroyBackup, skipBackupRequest } from './destroyBackup' /* 인프라 작업에 필요한 destroyBackup 모듈을 불러온다 */
import type { DatabaseBackup } from '../../observations/databaseBackup' /* databaseBackup에서 타입 정보만 가져온다 */
import { requestJson } from '../../api/client.ts' /* 인프라 작업에 필요한 client.ts 모듈을 불러온다 */
import { formatDateTimeWithSeconds } from '../../utils/time' /* 인프라 작업에 필요한 time 모듈을 불러온다 */

type Execution = { /* 인프라 작업에서 사용할 Execution 타입을 정의한다 */
  enabled: boolean; busy: boolean; variable_editing_enabled?: boolean; message?: string; code?: string | null /* 사용 여부 항목에 대응하는 값을 지정한다 */
  destroy_allowed?: boolean; destroy_message?: string; destroy_code?: string | null; preserves_database_backup?: boolean /* destroy_allowed 항목에 대응하는 값을 지정한다 */
  backs_up_database?: boolean /* backs_up_database 항목에 대응하는 값을 지정한다 */
} /* Execution의 처리 범위를 닫는다 */

export const executionErrors: Record<string, string> = { /* 인프라 작업의 executionErrors을 정한다 */
  ...destroyBackupErrors, /* 인프라 작업에서 앞 단계의 결과에 destroyBackupErrors, 처리를 이어 간다 */
  apply_destructive: '구성 계획에 삭제 또는 교체가 포함되어 중단했습니다.', /* apply_destructive 값에 표시할 문구를 연결한다 */
  state_changed: '등록된 Terraform 상태가 변경되었습니다. 현재 상태를 확인하세요.', /* 상태 변경된 값에 표시할 문구를 연결한다 */
  configuration_changed: '등록한 Terraform 구성과 파일이 일치하지 않습니다.', /* 구성 변경된 값에 표시할 문구를 연결한다 */
  aws_credentials: '실행기의 AWS 자격 증명을 확인하세요.', /* AWS 자격 증명 값에 표시할 문구를 연결한다 */
  stale_plan: '계획을 세운 뒤 설정이나 상태가 바뀌었습니다. 새 계획을 확인하세요.', /* 오래된 계획 값에 표시할 문구를 연결한다 */
  plan_expired: '계획이 만료되었습니다. 새 계획을 확인하세요.', /* plan_expired 값에 표시할 문구를 연결한다 */
  plan_unsupported: 'Terraform 계획을 검증할 수 없습니다.', /* plan_unsupported 항목에 대응하는 값을 지정한다 */
  plan_failed: 'Terraform 계획을 만들지 못했습니다.', /* 계획 실패 항목에 대응하는 값을 지정한다 */
  telegram_changed: '계획 확인 후 Telegram 설정이 바뀌었습니다. 계획을 다시 확인하세요.', /* telegram_changed 값에 표시할 문구를 연결한다 */
  telegram_invalid: '관리 VM의 deploy/.env에서 Telegram 봇 토큰과 채팅 ID를 확인한 뒤 update를 실행하세요.', /* telegram_invalid 값에 표시할 문구를 연결한다 */
  telegram_sync_failed: 'Telegram 설정을 저장하지 못해 인프라 적용을 시작하지 않았습니다. SSM 읽기·쓰기 권한과 SecureString 형식을 확인하고 다시 시도하세요.', /* telegram_sync_failed 항목에 대응하는 값을 지정한다 */
  apply_failed: 'Terraform 구성을 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.', /* apply_failed 항목에 대응하는 값을 지정한다 */
  destroy_failed: 'Terraform 삭제를 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.', /* destroy_failed 항목에 대응하는 값을 지정한다 */
  configuration_init_failed: 'Terraform 공급자나 모듈을 준비하지 못했습니다. 관리 VM의 레지스트리 연결과 Terraform 잠금 파일을 확인하세요.', /* configuration_init_failed 항목에 대응하는 값을 지정한다 */
  backup_bucket_not_empty: '백업 또는 버전이 들어 있는 S3 버킷의 삭제가 AWS에서 거부됐습니다.', /* 백업 버킷 미확인 비어 있는 값에 표시할 문구를 연결한다 */
  backup_retention_failed: 'DB 백업 S3를 삭제 대상에서 분리하지 못했습니다. 실행 기록을 확인하세요.', /* backup_retention_failed 항목에 대응하는 값을 지정한다 */
  destroy_incomplete: 'Terraform 실행 뒤 관리 리소스가 남아 있습니다. 실행 기록을 확인하세요.', /* destroy_incomplete 항목에 대응하는 값을 지정한다 */
  service_busy: '서비스 가동 또는 중지가 진행 중입니다.', /* 서비스 작업 진행 여부 값에 표시할 문구를 연결한다 */
  service_stop_required: '서비스를 중지하고 확인한 뒤 인프라를 삭제하세요.', /* service_stop_required 값에 표시할 문구를 연결한다 */
  service_state_unavailable: '서비스 중지 상태를 확인한 뒤 인프라를 삭제할 수 있습니다.', /* service_state_unavailable 값에 표시할 문구를 연결한다 */
  execution_interrupted: '실행기가 중단되었습니다. 현재 상태를 확인한 뒤 다시 시도하세요.', /* execution_interrupted 값에 표시할 문구를 연결한다 */
  runner_error: 'Terraform 실행기 설정을 확인하세요.', /* 실행기 오류 항목에 대응하는 값을 지정한다 */
} /* 인프라 작업의 처리 범위를 닫는다 */

export function TerraformActions({ stack, refresh, active, prerequisite, run, serviceBusy, onRun, onApplyPending, onPlanningChange, onBusyChange, onViewConsole }: { /* 인프라 작업의 TerraformActions을 화면에 구성한다 */
  stack?: ManagedStack; refresh: number; active: boolean; prerequisite?: OperationGuidance; run?: TerraformRun; onRun: (run: TerraformRun, action: TerraformAction) => void /* 스택 항목에 대응하는 값을 지정한다 */
  onApplyPending: (pending: boolean) => void; onPlanningChange: (pending: boolean) => void /* onApplyPending 호출에 필요한 인수를 정한다 */
  serviceBusy: boolean; onBusyChange: (busy: boolean, demoOnly?: boolean) => void; onViewConsole: () => void /* 서비스 작업 진행 여부 항목에 대응하는 값을 지정한다 */
}) { /* TerraformActions의 처리 단계를 마친다 */
  const root = stack && '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform' /* 루트 값을 결정할 조건을 비교한다 */
  const enabledScope = active && !prerequisite && Boolean(root) /* 사용 여부 범위 값을 결정할 조건을 비교한다 */
  const destroyDialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 destroyDialog을 보관할 참조를 만든다 */
  const destroyDialogId = useId() /* 인프라 작업에서 destroyDialogId를 관리할 훅을 호출한다 */
  const skipDialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 skipDialog을 보관할 참조를 만든다 */
  const skipDialogId = useId() /* 인프라 작업에서 skipDialogId를 관리할 훅을 호출한다 */
  const [typedName, setTypedName] = useState('') /* typedName를 화면 상태로 두고 갱신 함수를 받는다 */
  const [lastBackup, setLastBackup] = useState<string>() /* 마지막 백업을 화면 상태로 두고 갱신 함수를 받는다 */
  const destroyRequest = useRef<AbortController | null>(null) /* 렌더링 사이에 destroyRequest을 보관할 참조를 만든다 */
  const visible = usePageVisible() /* 인프라 작업에서 표시 여부를 관리할 훅을 호출한다 */
  const pending = useRef<{ action: 'apply' | 'destroy'; open: () => void } | undefined>(undefined) /* 렌더링 사이에 대기 중인을 보관할 참조를 만든다 */
  const planOpen = useRef(false) /* 렌더링 사이에 계획 열림 여부를 보관할 참조를 만든다 */
  const [execution, setExecution] = useState<Execution>() /* execution을 화면 상태로 두고 갱신 함수를 받는다 */
  const [executionRefresh, setExecutionRefresh] = useState(0) /* executionRefresh을 화면 상태로 두고 갱신 함수를 받는다 */
  const [statusError, setStatusError] = useState<OperationGuidance>() /* 상태 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [destroying, setDestroying] = useState(false) /* destroying을 화면 상태로 두고 갱신 함수를 받는다 */
  const [selectedFeedback, setSelectedFeedback] = useState<'apply' | 'destroy'>() /* selectedFeedback을 화면 상태로 두고 갱신 함수를 받는다 */
  const [destroyError, setDestroyError] = useState<OperationGuidance>() /* destroyError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [planBusy, setPlanBusy] = useState(false) /* 계획 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const runActive = terraformRunActive(run) /* terraformRunActive 호출 결과를 실행 활성 값으로 사용한다 */
  const executionBusy = Boolean(execution?.busy) /* Boolean 호출 결과를 executionBusy 값으로 사용한다 */
  const busy = destroying || planBusy || runActive || executionBusy /* 작업 진행 여부 값을 결정할 조건을 비교한다 */
  const demoOnly = executionBusy && execution?.code === 'failover_demo_busy' && !destroying && !planBusy && !runActive /* demoOnly 값을 결정할 조건을 비교한다 */
  const refreshExecution = useCallback(() => { /* refreshExecution 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    setExecution(undefined) /* Execution을 새 상태로 갱신한다 */
    setStatusError(undefined) /* 상태 오류를 새 상태로 갱신한다 */
    setExecutionRefresh((previous) => previous + 1) /* ExecutionRefresh을 새 상태로 갱신한다 */
  }, []) /* 인프라 작업에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* 인프라 작업 상태와 외부 동작을 동기화한다 */
    onBusyChange(active && busy, active && demoOnly) /* 인프라 작업에서 onBusyChange를 호출한다 */
    return () => onBusyChange(false) /* 인프라 작업 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, busy, demoOnly, onBusyChange]) /* 인프라 작업에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => () => destroyRequest.current?.abort(), []) /* 인프라 작업 상태와 외부 동작을 동기화한다 */
  useEffect(() => { /* 인프라 작업 상태와 외부 동작을 동기화한다 */
    if (!enabledScope) { /* 사용 여부 범위 조건이 성립하지 않는 경우를 처리한다 */
      destroyDialog.current?.close() /* destroyDialog을 TerraformActions 처리에 사용한다 */
      skipDialog.current?.close() /* skipDialog을 TerraformActions 처리에 사용한다 */
    } /* TerraformActions의 처리 범위를 닫는다 */
  }, [enabledScope]) /* 인프라 작업에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 인프라 작업 상태와 외부 동작을 동기화한다 */
    if (!enabledScope || !root || !visible) { /* 사용 여부 범위 조건이 성립하지 않는 경우를 처리한다 */
      pending.current = undefined /* pending.current 값이 아직 없음을 나타낸다 */
      setExecution(undefined) /* Execution을 새 상태로 갱신한다 */
      setStatusError(undefined) /* 상태 오류를 새 상태로 갱신한다 */
      return /* 인프라 작업 처리를 여기서 끝낸다 */
    } /* TerraformActions의 처리 범위를 닫는다 */
    const endpoint = root + '/execution' /* 인프라 작업의 엔드포인트를 정한다 */
    const controller = new AbortController() /* 인프라 작업 요청을 취소할 제어 객체를 만든다 */
    let timer: number | undefined /* let을 TerraformActions 처리에 사용한다 */
    async function update() { /* 인프라 작업에서 update 작업을 처리한다 */
      let locked = false /* locked를 거짓으로 설정한다 */
      try { /* 인프라 작업 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const result = await read<Execution>(endpoint, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) }) /* 비동기 작업을 마친 뒤 결과를 받는다 */
        if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          locked = result.busy /* 인프라 작업의 locked를 정한다 */
          setExecution(result) /* Execution을 새 상태로 갱신한다 */
          setStatusError(undefined) /* 상태 오류를 새 상태로 갱신한다 */
        } /* update의 처리 범위를 닫는다 */
      } catch (error) { /* 인프라 작업에서 처리 중 발생한 오류를 받아 처리한다 */
        if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        setExecution(undefined) /* Execution을 새 상태로 갱신한다 */
        setStatusError(error instanceof TerraformRequestError /* 상태 오류를 새 상태로 갱신한다 */
          ? operationGuidance(error.code, error.message, error.status) : operationGuidance()) /* 인프라 작업 조건이 참일 때 사용할 값을 정한다 */
      } finally { /* 인프라 작업 성공 여부와 관계없이 마무리한다 */
        // Recheck locks during review, not on a passive overview.
        if (!controller.signal.aborted && (locked || pending.current || destroyDialog.current?.open || skipDialog.current?.open || planOpen.current)) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          timer = window.setTimeout(() => { /* 타이머 타이머로 다음 처리를 예약한다 */
            if (locked || destroyDialog.current?.open || skipDialog.current?.open || planOpen.current) void update() /* locked 조건에 따라 인프라 작업 처리를 나눈다 */
          }, 5_000) /* 인프라 작업 콜백 실행 시점과 전달 인수를 정한다 */
        } /* update의 처리 범위를 닫는다 */
      } /* update의 처리 범위를 닫는다 */
    } /* update의 처리 범위를 닫는다 */
    void update() /* 인프라 작업 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 인프라 작업 예약을 취소해 중복 실행을 막는다 */
  }, [enabledScope, visible, root, runActive, executionRefresh, refresh, serviceBusy]) /* 인프라 작업에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const commonBlock = prerequisite ?? (!stack ? operationGuidance('stack_unselected') /* 조건에 맞춰 commonBlock을 선택한다 */
    : !active ? operationGuidance('loading') /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
    : destroying || destroyRequest.current ? operationGuidance('submitting') /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
    : serviceBusy ? operationGuidance('service_busy') /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
    : runActive ? operationGuidance('terraform_running') /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
    : executionBusy ? operationGuidance(execution?.code ?? 'state_busy', execution?.message) /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
    : statusError ?? (!execution ? operationGuidance('loading') /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
      : execution.enabled !== true ? operationGuidance(execution.code, execution.message, undefined, operationGuidance('runner_disabled')) /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
      : undefined)) /* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */
  const applyBlock = commonBlock ?? (planBusy ? operationGuidance('plan_running') : undefined) /* 조건에 맞춰 applyBlock을 선택한다 */
  const deleteBlock = applyBlock ?? (execution?.destroy_allowed !== true /* deleteBlock 값을 결정할 조건을 비교한다 */
    ? operationGuidance(execution?.destroy_code, execution?.destroy_message, undefined, operationGuidance('deletion_unavailable')) : undefined) /* 인프라 작업 조건이 참일 때 사용할 값을 정한다 */

  function review(action: 'apply' | 'destroy', open: () => void) { /* 작업, 열림 여부를 받아 인프라 작업의 review 작업을 처리한다 */
    if (pending.current) return /* pending.current 조건에 따라 인프라 작업 처리를 나눈다 */
    setDestroyError(undefined) /* DestroyError을 새 상태로 갱신한다 */
    setSelectedFeedback(action) /* SelectedFeedback을 새 상태로 갱신한다 */
    if (!enabledScope || !visible || destroying || serviceBusy || runActive || planBusy) return /* 사용 여부 범위 조건이 성립하지 않는 경우를 처리한다 */
    pending.current = { action, open } /* 인프라 작업의 pending.current을 정한다 */
    refreshExecution() /* 인프라 작업에서 refreshExecution을 호출한다 */
  } /* review의 처리 범위를 닫는다 */

  useEffect(() => { /* 인프라 작업 상태와 외부 동작을 동기화한다 */
    const check = pending.current /* 인프라 작업의 검사를 정한다 */
    if (!check || (!execution && !statusError)) return /* 검사 조건이 성립하지 않는 경우를 처리한다 */
    pending.current = undefined /* pending.current 값이 아직 없음을 나타낸다 */
    if (!enabledScope || !visible || statusError || (check.action === 'apply' ? applyBlock : deleteBlock)) return /* 사용 여부 범위 값이 비교 기준과 일치하는지 확인한다 */
    setSelectedFeedback(undefined) /* SelectedFeedback을 새 상태로 갱신한다 */
    check.open() /* 인프라 작업에서 open을 호출한다 */
  }, [enabledScope, visible, execution, statusError, applyBlock, deleteBlock]) /* 인프라 작업에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const backupFailure = failedDestroyBackup(run) /* failedDestroyBackup 호출 결과를 백업 실패 값으로 사용한다 */
  const skipRequest = stack && skipBackupRequest(run, stack.display_name, typedName) /* skipRequest 값을 결정할 조건을 비교한다 */

  function openSkip() { /* 인프라 작업에서 skip을 연다 */
    setTypedName('') /* TypedName를 새 상태로 갱신한다 */
    setLastBackup(undefined) /* 마지막 백업을 새 상태로 갱신한다 */
    skipDialog.current?.showModal() /* skipDialog을 openSkip 처리에 사용한다 */
  } /* openSkip의 처리 범위를 닫는다 */

  // 예외 삭제를 누르기 전에 복원에 쓸 수 있는 마지막 백업을 보여 준다.
  async function loadLastBackup(stackId: string) { /* 인프라 작업에서 마지막 백업을 불러온다 */
    setLastBackup('확인 중') /* 마지막 백업을 새 상태로 갱신한다 */
    let text = '확인하지 못했습니다.' /* 인프라 작업의 문자열을 정한다 */
    try { /* 인프라 작업 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const backup = await requestJson<DatabaseBackup>('/api/stacks/' + encodeURIComponent(stackId) + '/database-backup', /* 비동기 작업을 마친 뒤 백업을 받는다 */
        'DB 백업 정보를 조회하지 못했습니다.', { signal: AbortSignal.timeout(20_000) }) /* ‘백업 정보를 조회하지 못했습니다’ 문구를 인프라 작업에 포함한다 */
      if (backup.stack_id === stackId && backup.status === 'verified' && backup.latest_backup) { /* 인프라 작업의 스택 식별자 조건을 검사한다 */
        const created = backup.latest_backup.created_at /* 인프라 작업의 생성을 정한다 */
        text = (created ? formatDateTimeWithSeconds(new Date(created)) : '시각 미확인') + ' · ' + backup.latest_backup.backup_id /* 조건에 맞춰 문자열을 선택한다 */
      } else if (backup.status === 'no_backup') text = '현재 DB 서버가 만든 완료 백업이 없습니다.' /* backup.status 값이 비교 기준과 일치하는지 확인한다 */
      else if (backup.status === 'not_configured') text = '이 스택에 연결된 S3 백업이 없습니다.' /* backup.status 값이 비교 기준과 일치하는지 확인한다 */
    } catch { /* 인프라 작업에서 처리 중 발생한 오류를 받아 처리한다 */
      // 조회하지 못해도 실패 안내를 보고 결정할 수 있다.
    } /* loadLastBackup의 처리 범위를 닫는다 */
    setLastBackup(text) /* 마지막 백업을 새 상태로 갱신한다 */
  } /* loadLastBackup의 처리 범위를 닫는다 */

  async function destroy(dialog = destroyDialog, body?: object) { /* 대화상자, 본문을 받아 인프라 작업의 destroy 작업을 처리한다 */
    if (!stack || !root || !dialog.current?.open || deleteBlock || destroyRequest.current) return /* 스택 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 인프라 작업 요청을 취소할 제어 객체를 만든다 */
    destroyRequest.current = controller /* 인프라 작업의 destroyRequest.current을 정한다 */
    dialog.current.close() /* dialog.current을 닫는다 */
    setDestroying(true) /* Destroying을 새 상태로 갱신한다 */
    setDestroyError(undefined) /* DestroyError을 새 상태로 갱신한다 */
    try { /* 인프라 작업 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) /* any 호출 결과를 신호 값으로 사용한다 */
      const destroyRun = await post<TerraformRun>(root + '/destroy', body, signal) /* 비동기 작업을 마친 뒤 destroyRun을 받는다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      if (!destroyRun.run_id || destroyRun.stack_id !== stack.stack_id) throw new Error('선택한 스택의 삭제 실행을 확인하지 못했습니다.') /* 인프라 작업의 스택 식별자 조건을 검사한다 */
      onRun(destroyRun, 'destroy') /* 인프라 작업에서 onRun을 호출한다 */
      onViewConsole() /* 인프라 작업에서 onViewConsole를 호출한다 */
    } catch (error) { /* 인프라 작업에서 처리 중 발생한 오류를 받아 처리한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      setSelectedFeedback('destroy') /* SelectedFeedback을 새 상태로 갱신한다 */
      if (error instanceof TerraformRequestError) { /* 오류 조건에 따라 인프라 작업 처리를 나눈다 */
        setDestroyError(operationGuidance(error.code, error.message, error.status)) /* DestroyError을 새 상태로 갱신한다 */
        if (error.status === 409) refreshExecution() /* error.status 값이 비교 기준과 일치하는지 확인한다 */
      } else { /* 인프라 작업에서 앞 조건에 해당하지 않는 경우를 처리한다 */
        setDestroyError({ /* DestroyError을 새 상태로 갱신한다 */
          reason: '삭제 요청의 결과를 확인하지 못했습니다.', /* 사유 값에 표시할 문구를 연결한다 */
          next: '인프라 콘솔 로그와 실행 기록을 확인한 뒤 다시 시도하세요.', /* 다음 값에 표시할 문구를 연결한다 */
        }) /* destroy의 처리 범위를 닫는다 */
        refreshExecution() /* 인프라 작업에서 refreshExecution을 호출한다 */
      } /* destroy의 처리 범위를 닫는다 */
    } finally { /* 인프라 작업 성공 여부와 관계없이 마무리한다 */
      if (destroyRequest.current === controller) { /* destroyRequest.current 값이 비교 기준과 일치하는지 확인한다 */
        destroyRequest.current = null /* destroyRequest.current 값이 아직 없음을 나타낸다 */
        if (!controller.signal.aborted) setDestroying(false) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* destroy의 처리 범위를 닫는다 */
    } /* destroy의 처리 범위를 닫는다 */
  } /* destroy의 처리 범위를 닫는다 */

  return <div className="console-terraform-actions">{/* 인프라 작업 영역을 배치한다 */}
    <div className="console-terraform-action-buttons">{/* 인프라 작업 영역을 배치한다 */}
      {stack && root ? <TerraformPlanControl key={stack.stack_id} root={root} stack={stack} active={enabledScope} /* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */
        block={commonBlock} variableEditing={execution?.variable_editing_enabled === true} /* block을 하위 컴포넌트에 전달한다 */
        onRun={(applied) => onRun(applied, 'apply')} onApplyPending={onApplyPending} onPlanningChange={onPlanningChange} onBusyChange={setPlanBusy} onViewConsole={onViewConsole} /* onRun을 하위 컴포넌트에 전달한다 */
        onExecutionBlocked={refreshExecution} onTrigger={(open) => review('apply', open)} /* onExecutionBlocked를 하위 컴포넌트에 전달한다 */
        onReviewChange={(open) => { planOpen.current = open }} /> /* onReviewChange를 하위 컴포넌트에 전달한다 */
        : <button type="button" className="btn btn-solid ops-button" onClick={() => setSelectedFeedback('apply')}>인프라 구성</button>}{/* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */}
      <button type="button" className="btn btn-danger ops-button" aria-haspopup="dialog" /* 인프라 작업 작업 버튼을 화면에 배치한다 */
        onClick={() => review('destroy', () => destroyDialog.current?.showModal())} aria-busy={destroying}>인프라 삭제</button>{/* 인프라 작업에서 클릭할 때 처리할 작업을 연결한다 */}
      {stack && backupFailure && <button type="button" className="btn btn-outline ops-button" aria-haspopup="dialog" disabled={busy} /* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */
        onClick={() => review('destroy', () => { openSkip(); void loadLastBackup(stack.stack_id) })}>백업 없이 삭제</button>}{/* 인프라 작업에서 클릭할 때 처리할 작업을 연결한다 */}
    </div>{/* 인프라 작업 영역을 닫는다 */}
    <OperationFeedback action={selectedFeedback === 'apply' ? '인프라 구성' : selectedFeedback === 'destroy' ? '인프라 삭제' : undefined} /* 인프라 작업에서 OperationFeedback을 렌더링한다 */
      guidance={selectedFeedback === 'apply' ? applyBlock : destroyError ?? deleteBlock} />{/* guidance를 하위 컴포넌트에 전달한다 */}
    {stack && <ConfirmDialog dialog={destroyDialog} className="console-terraform-dialog" danger /* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */
      titleId={destroyDialogId} title="인프라를 삭제할까요?" descriptionId={destroyDialogId + '-description'} /* 제목 ID를 하위 컴포넌트에 전달한다 */
      confirmLabel="삭제 실행" disabled={Boolean(deleteBlock)} onConfirm={() => void destroy()}>{/* confirmLabel 값을 결정할 조건을 비교한다 */}
      <div id={destroyDialogId + '-description'}>{/* 인프라 작업 영역을 배치한다 */}
        <p><strong>{stack.display_name}</strong> · {stack.vpc_mode === 'terraform' ? stack.configuration_id : stack.project} · {stack.region}{/* stack.display_name를 문단에 표시한다 */}
          {stack.vpc_id && <> · {stack.vpc_id}</>}{/* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */}
        </p>{/* 인프라 작업 문단을 닫는다 */}
        {stack.vpc_mode === 'terraform' /* 인프라 작업 값과 기대값을 비교한다 */
          ? <p>이 스택의 마지막 적용본으로 Terraform이 관리하는 리소스를 삭제합니다. 일반 스택에는 DB 백업이나 S3 보존이 적용되지 않습니다.</p> /* 인프라 작업 조건이 참일 때 사용할 값을 정한다 */
          : <p>선택한 스택에서 Terraform이 관리하는 AWS 리소스를 삭제합니다.</p>}{/* 인프라 작업 조건이 거짓일 때 사용할 값을 정한다 */}
        {execution?.preserves_database_backup === true && <p>등록된 DB 백업 S3와 저장된 객체 버전은 보존합니다.</p>}{/* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */}
        {execution?.backs_up_database === true && <>{/* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */}
          <p>서비스가 켜져 있으면 삭제 직전에 백업합니다. 중지되어 있으면 서비스를 중지할 때 만든 백업을 사용합니다.</p>{/* 인프라 작업 문단을 배치한다 */}
          <p><strong>확인된 백업이 없으면 삭제하지 않습니다.</strong></p>{/* ‘확인된 백업이 없으면 삭제하지 않습니다.’ 문단을 표시한다 */}
          <p><strong>백업 시작 이후의 쓰기는 복원되지 않을 수 있습니다.</strong></p>{/* ‘백업 시작 이후의 쓰기는 복원되지 않을 수 있습니다.’ 문단을 표시한다 */}
        </>}{/* 인프라 작업에서 여러 요소를 추가 태그 없이 묶는다 */}
      </div>{/* 인프라 작업 영역을 닫는다 */}
      <OperationFeedback action="인프라 삭제" guidance={deleteBlock} />{/* 인프라 작업에서 OperationFeedback을 렌더링한다 */}
    </ConfirmDialog>}{/* 인프라 작업 ConfirmDialog을 닫는다 */}
    {stack && <ConfirmDialog dialog={skipDialog} className="console-terraform-dialog" danger /* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */
      titleId={skipDialogId} title="DB 백업 없이 삭제할까요?" descriptionId={skipDialogId + '-description'} /* 제목 ID를 하위 컴포넌트에 전달한다 */
      confirmLabel="백업 없이 삭제" disabled={Boolean(deleteBlock) || !skipRequest} /* confirmLabel 값을 결정할 조건을 비교한다 */
      onConfirm={() => void destroy(skipDialog, skipRequest)}>{/* onConfirm을 하위 컴포넌트에 전달한다 */}
      <div id={skipDialogId + '-description'}>{/* 인프라 작업 영역을 배치한다 */}
        <p><strong>{stack.display_name}</strong> · {stack.vpc_mode === 'terraform' ? stack.configuration_id : stack.project} · {stack.region}{/* stack.display_name를 문단에 표시한다 */}
          {stack.vpc_id && <> · {stack.vpc_id}</>}{/* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */}
        </p>{/* 인프라 작업 문단을 닫는다 */}
        {backupFailure && <p>{backupFailure.reason}</p>}{/* 표시 조건에 맞는 인프라 작업 내용만 렌더링한다 */}
        <p>마지막 성공 백업: <strong>{lastBackup}</strong></p>{/* ‘마지막 성공 백업:’ 문단을 표시한다 */}
        <p>백업에 없는 아이템과 계정은 복구할 수 없습니다. 승인한 기록은 실패 이유와 함께 남습니다.</p>{/* 인프라 작업 문단을 배치한다 */}
      </div>{/* 인프라 작업 영역을 닫는다 */}
      <div className="console-plan-configuration">{/* 인프라 작업 영역을 배치한다 */}
        <label htmlFor={skipDialogId + '-name'}>계속하려면 스택 이름을 입력하세요: <code>{stack.display_name}</code></label>{/* ‘계속하려면 스택 이름을 입력하세요:’ 입력 안내를 표시한다 */}
        <input id={skipDialogId + '-name'} value={typedName} autoComplete="off" spellCheck={false} /* 인프라 작업 입력란을 배치한다 */
          onChange={(event) => setTypedName(event.target.value)} />{/* 인프라 작업에서 입력값이 바뀔 때 상태를 갱신한다 */}
      </div>{/* 인프라 작업 영역을 닫는다 */}
      <OperationFeedback action="백업 없이 삭제" guidance={deleteBlock} />{/* 인프라 작업에서 OperationFeedback을 렌더링한다 */}
    </ConfirmDialog>}{/* 인프라 작업 ConfirmDialog을 닫는다 */}
  </div> /* 인프라 작업 영역을 닫는다 */
} /* TerraformActions의 처리 범위를 닫는다 */
