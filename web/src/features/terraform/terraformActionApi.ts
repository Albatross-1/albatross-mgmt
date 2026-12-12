import { ApiError, requestJson } from '../../api/client.ts'

export class TerraformRequestError extends ApiError {}

export function terraformExecutionBlocked(error: unknown) {
  return error instanceof TerraformRequestError && (
    error.code === 'state_busy' || error.code === 'service_busy'
    || error.code === 'service_stop_required' || error.code === 'service_state_unavailable'
  )
}

export function terraformPlanInvalidated(error: unknown) {
  return error instanceof TerraformRequestError && (
    [401, 403, 404, 410].includes(error.status) || error.code === 'stale_plan'
    || error.code === 'plan_not_ready' || error.code === 'revision_conflict'
  )
}

export function canRetryTerraformPlanRead(error: unknown) {
  return !(error instanceof TerraformRequestError) || error.status >= 500
    || error.status === 429 || error.code === 'state_busy' || error.code === 'service_busy'
}

export async function readTerraform<T>(path: string, init?: RequestInit): Promise<T> {
  return requestJson<T>(path, 'Terraform 요청을 처리하지 못했습니다.', {
    ...init, errorType: TerraformRequestError, invalidResponse: 'Terraform 응답을 확인할 수 없습니다.',
  })
}

function mutateTerraform<T>(method: 'POST' | 'PUT', path: string, input: object | undefined, signal?: AbortSignal) {
  return readTerraform<T>(path, {
    method, signal,
    headers: { 'Content-Type': 'application/json', 'X-Albatross-Terraform': '1' },
    body: JSON.stringify(input),
  })
}

export function postTerraform<T>(path: string, input?: object, signal?: AbortSignal) {
  return mutateTerraform<T>('POST', path, input, signal)
}

export function putTerraform<T>(path: string, input: object, signal: AbortSignal) {
  return mutateTerraform<T>('PUT', path, input, signal)
}
