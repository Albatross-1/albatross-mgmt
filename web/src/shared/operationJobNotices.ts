import type { Deployment } from '../features/ansible/DeploymentRunDetails' /* DeploymentRunDetails에서 타입 정보만 가져온다 */
import type { TerraformProgressState, TerraformRun } from '../features/terraform/terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */
import type { OperationToast } from './operationToastState' /* operationToastState에서 타입 정보만 가져온다 */

export type TerraformAction = 'apply' | 'destroy' /* 작업 알림에서 사용할 TerraformAction 타입을 정의한다 */
export const terraformActionLabel = { apply: '인프라 구성', destroy: '인프라 삭제' } /* 작업 알림의 Terraform 작업 라벨을 정한다 */

export function terraformOutcome(run: TerraformRun, action: TerraformAction, /* 실행, 작업을 받아 작업 알림의 terraformOutcome 작업을 처리한다 */
  verification: TerraformProgressState['verification'], destroyNoChanges?: boolean): Pick<OperationToast, 'title' | 'status'> | undefined { /* 검증 항목에 대응하는 값을 지정한다 */
  if (run.status === 'failed' || run.status === 'canceled' || run.status === 'cancelled') { /* run.status 값이 비교 기준과 일치하는지 확인한다 */
    const ending = run.status === 'failed' ? '실패' : '취소' /* ending 값을 결정할 조건을 비교한다 */
    return { title: terraformActionLabel[action] + ' ' + ending, status: 'error' } /* 작업 알림 처리 결과를 호출부에 반환한다 */
  } /* terraformOutcome의 처리 범위를 닫는다 */
  if (run.status !== 'succeeded') return /* run.status 값이 비교 기준과 일치하는지 확인한다 */
  if (action === 'apply') { /* 작업 값이 비교 기준과 일치하는지 확인한다 */
    if (verification === 'confirmed') return { title: '인프라 구성 완료', status: 'success' } /* 검증 조건에 해당하면 여기서 결과를 반환한다 */
  } else if (destroyNoChanges !== undefined) { /* destroyNoChanges 값이 있는지 확인한다 */
    return { title: destroyNoChanges ? '인프라 삭제 대상 없음' : '인프라 삭제 완료', status: 'success' } /* 작업 알림 처리 결과를 호출부에 반환한다 */
  } /* terraformOutcome의 처리 범위를 닫는다 */
} /* terraformOutcome의 처리 범위를 닫는다 */

export function serviceOutcome(run: Deployment): Pick<OperationToast, 'title' | 'status'> | undefined { /* 실행을 받아 작업 알림의 serviceOutcome 작업을 처리한다 */
  const label = run.action === 'stop' ? '서비스 중지' : '서비스 가동' /* 라벨 값을 결정할 조건을 비교한다 */
  if (run.status === 'failed') return { title: label + ' 실패', status: 'error' } /* run.status 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.status !== 'succeeded') return /* run.status 값이 비교 기준과 일치하는지 확인한다 */
  const code = run.action === 'stop' ? 'already_stopped' : 'already_running' /* 코드 값을 결정할 조건을 비교한다 */
  return { title: run.events.some((event) => event.code === code && event.status !== 'failed') /* 작업 알림의 조건 충족 여부를 반환한다 */
    ? label + ' 변경 없음' : label + ' 완료', status: 'success' } /* 작업 알림 조건이 참일 때 사용할 값을 정한다 */
} /* serviceOutcome의 처리 범위를 닫는다 */
