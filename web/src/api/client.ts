// Reads are scoped by the caller. Never retry a mutation or cache a response here.
export class ApiError extends Error { /* API 통신 관련 데이터와 동작을 ApiError 클래스에 모은다 */
  readonly status: number /* readonly를 ApiError 처리에 사용한다 */
  readonly code?: string /* readonly를 ApiError 처리에 사용한다 */
  readonly reasonCode?: string /* readonly를 ApiError 처리에 사용한다 */

  constructor(status: number, code: string | undefined, message: string, reasonCode?: string) { /* API 통신에서 constructor을 호출한다 */
    super(message) /* API 통신에서 super을 호출한다 */
    this.status = status /* API 통신의 this.status을 정한다 */
    this.code = code /* API 통신의 this.code를 정한다 */
    this.reasonCode = reasonCode /* API 통신의 this.reasonCode를 정한다 */
  } /* ApiError의 처리 범위를 닫는다 */
} /* ApiError의 처리 범위를 닫는다 */

export function managementFetch(path: string, init?: RequestInit) { /* 경로, init을 받아 API 통신의 managementFetch 작업을 처리한다 */
  return fetch(path, { ...init, credentials: 'same-origin', cache: 'no-store' }) /* fetch 호출 결과를 반환한다 */
} /* managementFetch의 처리 범위를 닫는다 */

export function jsonPost(body: object, key?: string, headers?: Record<string, string>): RequestInit { /* 본문, 키를 받아 API 통신의 jsonPost 작업을 처리한다 */
  return { /* API 통신 처리 결과를 호출부에 반환한다 */
    method: 'POST', body: JSON.stringify(body), /* method 항목에 대응하는 값을 지정한다 */
    headers: { 'Content-Type': 'application/json', ...headers, ...(key && { 'Idempotency-Key': key }) }, /* 헤더 항목에 대응하는 값을 지정한다 */
  } /* jsonPost의 처리 범위를 닫는다 */
} /* jsonPost의 처리 범위를 닫는다 */

type Options = RequestInit & { /* API 통신에서 사용할 Options 타입을 정의한다 */
  errorType?: typeof ApiError /* 오류 자료형 항목에 대응하는 값을 지정한다 */
  networkError?: string /* 네트워크 오류 항목에 대응하는 값을 지정한다 */
  invalidResponse?: string /* 유효하지 않은 응답 항목에 대응하는 값을 지정한다 */
} /* Options의 처리 범위를 닫는다 */

function nonempty(value: unknown) { /* 값을 받아 API 통신의 nonempty 작업을 처리한다 */
  return typeof value === 'string' && value.trim() ? value : undefined /* API 통신의 조건 충족 여부를 반환한다 */
} /* nonempty의 처리 범위를 닫는다 */

// HTTP failures retain FastAPI's structured detail. Abort, network, and invalid
// JSON on success stay distinct so a caller can decide whether a retry is safe.
export async function requestJson<T>(path: string, fallback: string, options: Options = {}): Promise<T> { /* 경로, fallback을 받아 API 통신의 requestJson 작업을 처리한다 */
  const { errorType: Failure = ApiError, networkError, invalidResponse, ...init } = options /* API 통신의 errorType: Failure = ApiError을 정한다 */
  const response = await managementFetch(path, init).catch((error) => { /* 비동기 작업을 마친 뒤 응답을 받는다 */
    if (init.signal?.aborted || !networkError) throw error /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    throw new Error(networkError) /* API 통신 오류를 호출한 곳에 전달한다 */
  }) /* requestJson의 처리 범위를 닫는다 */
  const data = await response.json().catch((error) => { /* 비동기 작업을 마친 뒤 데이터를 받는다 */
    if (init.signal?.aborted) throw error /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
    if (response.ok) throw new Error(invalidResponse ?? fallback) /* HTTP 응답이 성공 범위인지 확인한다 */
    return undefined /* API 통신 결과가 없음을 반환한다 */
  }) /* requestJson의 처리 범위를 닫는다 */
  if (!response.ok) { /* HTTP 응답이 성공 범위인지 확인한다 */
    const detail = data?.detail /* API 통신의 상세 정보를 정한다 */
    const code = nonempty(detail?.code) /* nonempty 호출 결과를 코드 값으로 사용한다 */
    const validation = Array.isArray(detail) /* isArray 호출 결과를 validation 값으로 사용한다 */
      ? detail.map((item) => nonempty(item?.msg)).filter(Boolean).join(' · ') : '' /* API 통신 조건이 참일 때 사용할 값을 정한다 */
    const message = nonempty(detail) ?? nonempty(detail?.message) ?? nonempty(validation) ?? fallback /* nonempty 호출 결과를 메시지 값으로 사용한다 */
    throw new Failure(response.status, code, message, nonempty(detail?.reason_code)) /* API 통신 오류를 호출한 곳에 전달한다 */
  } /* requestJson의 처리 범위를 닫는다 */
  if (data == null && invalidResponse) throw new Error(invalidResponse) /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
  return data as T /* API 통신 처리 결과를 호출부에 반환한다 */
} /* requestJson의 처리 범위를 닫는다 */
