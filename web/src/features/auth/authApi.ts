import { managementFetch } from '../../api/client.ts' /* 인증 요청에 필요한 client.ts 모듈을 불러온다 */
export type Session = { username: string } /* 인증 요청에서 사용할 Session 타입을 정의한다 */

export class AuthError extends Error { /* 인증 요청 관련 데이터와 동작을 AuthError 클래스에 모은다 */
  constructor(public status: number) { /* 인증 요청에서 constructor을 호출한다 */
    super('Account request failed') /* 인증 요청에서 super을 호출한다 */
  } /* AuthError의 처리 범위를 닫는다 */
} /* AuthError의 처리 범위를 닫는다 */

async function authRequest(path: string, options?: RequestInit) { /* 경로, 옵션을 받아 인증 요청의 authRequest 작업을 처리한다 */
  const response = await managementFetch(`/api/auth/${path}`, options) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  if (!response.ok) throw new AuthError(response.status) /* HTTP 응답이 성공 범위인지 확인한다 */
  return response /* 응답을 호출부에 반환한다 */
} /* authRequest의 처리 범위를 닫는다 */

export async function getSession(signal?: AbortSignal): Promise<Session | null> { /* 인증 요청에서 세션을 가져온다 */
  try { /* 인증 요청 작업 중 발생할 예외를 이 범위에서 처리한다 */
    const response = await authRequest('session', { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
    const result: unknown = await response.json() /* 비동기 작업을 마친 뒤 결과를 받는다 */
    if (!result || typeof result !== 'object' || !('username' in result) || typeof result.username !== 'string' || !result.username) { /* 인증 요청 값의 자료형을 검사한다 */
      throw new Error('Invalid session response') /* 인증 요청 오류를 호출한 곳에 전달한다 */
    } /* getSession의 처리 범위를 닫는다 */
    return { username: result.username } /* 인증 요청 처리 결과를 호출부에 반환한다 */
  } catch (error) { /* 인증 요청에서 처리 중 발생한 오류를 받아 처리한다 */
    if (error instanceof AuthError && error.status === 401) return null /* 오류 조건에 해당하면 여기서 결과를 반환한다 */
    throw error /* 인증 요청 오류를 호출한 곳에 전달한다 */
  } /* getSession의 처리 범위를 닫는다 */
} /* getSession의 처리 범위를 닫는다 */

async function submitAuth(path: string, body?: Record<string, string>) { /* 인증 요청에서 인증을 접수한다 */
  await authRequest(path, { /* 인증 요청에서 authRequest을 호출한다 */
    method: 'POST', /* method 항목에 대응하는 값을 지정한다 */
    headers: body ? { 'Content-Type': 'application/json' } : undefined, /* 헤더 항목에 대응하는 값을 지정한다 */
    body: body ? JSON.stringify(body) : undefined, /* 본문 항목에 대응하는 값을 지정한다 */
  }) /* submitAuth의 처리 범위를 닫는다 */
} /* submitAuth의 처리 범위를 닫는다 */

export function signIn(username: string, password: string) { /* 사용자 이름, 비밀번호를 받아 인증 요청의 signIn 작업을 처리한다 */
  return submitAuth('login', { username, password }) /* submitAuth 호출 결과를 반환한다 */
} /* signIn의 처리 범위를 닫는다 */

export function signOut() { /* 인증 요청에서 signOut 작업을 처리한다 */
  return submitAuth('logout') /* submitAuth 호출 결과를 반환한다 */
} /* signOut의 처리 범위를 닫는다 */

export function changePassword(currentPassword: string, newPassword: string) { /* 현재 비밀번호, 신규 비밀번호를 받아 인증 요청의 changePassword 작업을 처리한다 */
  return submitAuth('password', { current_password: currentPassword, new_password: newPassword }) /* submitAuth 호출 결과를 반환한다 */
} /* changePassword의 처리 범위를 닫는다 */

export async function passwordRecoveryEnabled(signal: AbortSignal) { /* 신호를 받아 인증 요청의 passwordRecoveryEnabled 작업을 처리한다 */
  const response = await authRequest('password/recovery', { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  const result: { enabled?: boolean } | null = await response.json() /* 비동기 작업을 마친 뒤 결과를 받는다 */
  return result?.enabled === true /* 인증 요청의 조건 충족 여부를 반환한다 */
} /* passwordRecoveryEnabled의 처리 범위를 닫는다 */

export async function resetPassword(newPassword: string) { /* 인증 요청에서 비밀번호를 초기화한다 */
  const response = await authRequest('password/reset', { /* 비동기 작업을 마친 뒤 응답을 받는다 */
    method: 'POST', /* method 항목에 대응하는 값을 지정한다 */
    headers: { 'Content-Type': 'application/json' }, /* 헤더 항목에 대응하는 값을 지정한다 */
    body: JSON.stringify({ new_password: newPassword }), /* 본문 항목에 대응하는 값을 지정한다 */
  }) /* resetPassword의 처리 범위를 닫는다 */
  if (response.status !== 204) throw new AuthError(response.status) /* response.status 값이 비교 기준과 일치하는지 확인한다 */
} /* resetPassword의 처리 범위를 닫는다 */
