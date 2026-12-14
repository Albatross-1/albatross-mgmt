import type { Deployment } from '../features/ansible/DeploymentRunDetails'
import type { TerraformProgressState, TerraformRun } from '../features/terraform/terraformProgressState'
import type { OperationToast } from './operationToastState'

export type TerraformAction = 'apply' | 'destroy'
export const terraformActionLabel = { apply: '인프라 구성', destroy: '인프라 삭제' }

export function terraformOutcome(run: TerraformRun, action: TerraformAction,
  verification: TerraformProgressState['verification'], destroyNoChanges?: boolean): Pick<OperationToast, 'title' | 'status'> | undefined {
  if (run.status === 'failed' || run.status === 'canceled' || run.status === 'cancelled') {
    const ending = run.status === 'failed' ? '실패' : '취소'
    return { title: terraformActionLabel[action] + ' ' + ending, status: 'error' }
  }
  if (run.status !== 'succeeded') return
  if (action === 'apply') {
    if (verification === 'confirmed') return { title: '인프라 구성 완료', status: 'success' }
  } else if (destroyNoChanges !== undefined) {
    return { title: destroyNoChanges ? '인프라 삭제 대상 없음' : '인프라 삭제 완료', status: 'success' }
  }
}

export function serviceOutcome(run: Deployment): Pick<OperationToast, 'title' | 'status'> | undefined {
  const label = run.action === 'stop' ? '서비스 중지' : '서비스 가동'
  if (run.status === 'failed') return { title: label + ' 실패', status: 'error' }
  if (run.status !== 'succeeded') return
  const code = run.action === 'stop' ? 'already_stopped' : 'already_running'
  return { title: run.events.some((event) => event.code === code && event.status !== 'failed')
    ? label + ' 변경 없음' : label + ' 완료', status: 'success' }
}
