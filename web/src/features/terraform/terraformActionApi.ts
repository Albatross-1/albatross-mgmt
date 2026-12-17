import { ApiError, requestJson } from '../../api/client.ts' /* 인프라 요청에 필요한 client.ts 모듈을 불러온다 */

export class TerraformRequestError extends ApiError {} /* 인프라 요청 관련 데이터와 동작을 TerraformRequestError 클래스에 모은다 */

export function terraformExecutionBlocked(error: unknown) { /* 오류를 받아 인프라 요청의 terraformExecutionBlocked 작업을 처리한다 */
  return error instanceof TerraformRequestError && ( /* 인프라 요청 처리 결과를 호출부에 반환한다 */
    error.code === 'state_busy' || error.code === 'service_busy' /* 인프라 요청 값과 기대값을 비교한다 */
    || error.code === 'service_stop_required' || error.code === 'service_state_unavailable' /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  ) /* terraformExecutionBlocked의 인수 구성을 마친다 */
} /* terraformExecutionBlocked의 처리 범위를 닫는다 */

export function terraformPlanInvalidated(error: unknown) { /* 오류를 받아 인프라 요청의 terraformPlanInvalidated 작업을 처리한다 */
  return error instanceof TerraformRequestError && ( /* 인프라 요청 처리 결과를 호출부에 반환한다 */
    [401, 403, 404, 410].includes(error.status) || error.code === 'stale_plan' /* 인프라 요청 값과 기대값을 비교한다 */
    || error.code === 'plan_not_ready' || error.code === 'revision_conflict' /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  ) /* terraformPlanInvalidated의 인수 구성을 마친다 */
} /* terraformPlanInvalidated의 처리 범위를 닫는다 */

export function canRetryTerraformPlanRead(error: unknown) { /* 인프라 요청에서 retry_terraform_plan_read 조건을 확인한다 */
  return !(error instanceof TerraformRequestError) || error.status >= 500 /* 인프라 요청의 조건 충족 여부를 반환한다 */
    || error.status === 429 || error.code === 'state_busy' || error.code === 'service_busy' /* 앞 조건이 거짓이면 이 조건도 검사한다 */
} /* canRetryTerraformPlanRead의 처리 범위를 닫는다 */

export async function readTerraform<T>(path: string, init?: RequestInit): Promise<T> { /* 인프라 요청에서 Terraform을 읽는다 */
  return requestJson<T>(path, 'Terraform 요청을 처리하지 못했습니다.', { /* 인프라 요청 처리 결과를 호출부에 반환한다 */
    ...init, errorType: TerraformRequestError, invalidResponse: 'Terraform 응답을 확인할 수 없습니다.', /* 인프라 요청에서 앞 단계의 결과에 init, 처리를 이어 간다 */
  }) /* readTerraform의 처리 범위를 닫는다 */
} /* readTerraform의 처리 범위를 닫는다 */

function mutateTerraform<T>(method: 'POST' | 'PUT', path: string, input: object | undefined, signal?: AbortSignal) { /* method, 경로를 받아 인프라 요청의 mutateTerraform 작업을 처리한다 */
  return readTerraform<T>(path, { /* 인프라 요청 처리 결과를 호출부에 반환한다 */
    method, signal, /* method를 관련 항목에 포함한다 */
    headers: { 'Content-Type': 'application/json', 'X-Albatross-Terraform': '1' }, /* 헤더 항목에 대응하는 값을 지정한다 */
    body: JSON.stringify(input), /* 본문 항목에 대응하는 값을 지정한다 */
  }) /* mutateTerraform의 처리 범위를 닫는다 */
} /* mutateTerraform의 처리 범위를 닫는다 */

export function postTerraform<T>(path: string, input?: object, signal?: AbortSignal) { /* 경로, 입력을 받아 인프라 요청의 postTerraform 작업을 처리한다 */
  return mutateTerraform<T>('POST', path, input, signal) /* 인프라 요청 처리 결과를 호출부에 반환한다 */
} /* postTerraform의 처리 범위를 닫는다 */

export function putTerraform<T>(path: string, input: object, signal: AbortSignal) { /* 인프라 요청에서 Terraform을 저장한다 */
  return mutateTerraform<T>('PUT', path, input, signal) /* 인프라 요청 처리 결과를 호출부에 반환한다 */
} /* putTerraform의 처리 범위를 닫는다 */
