export class TerraformRequestError extends Error {
  readonly status: number
  readonly code: string | undefined

  constructor(status: number, code: string | undefined, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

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
  const response = await fetch(path, { cache: 'no-store', ...init })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new TerraformRequestError(response.status, payload?.detail?.code,
    payload?.detail?.message ?? 'Terraform 요청을 처리하지 못했습니다.')
  if (!payload) throw new Error('Terraform 응답을 확인할 수 없습니다.')
  return payload as T
}

export function postTerraform<T>(path: string, input: object, signal?: AbortSignal) {
  return readTerraform<T>(path, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json', 'X-Albatross-Terraform': '1' },
    body: JSON.stringify(input),
  })
}
