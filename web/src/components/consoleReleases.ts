export const imageLabels = { web: '관리 웹', api: 'FastAPI', worker: 'CCE 워커', ansible: 'Ansible 실행기' } /* 업데이트 이력의 이미지 라벨 목록을 정한다 */
export const imageRoles = Object.keys(imageLabels) as (keyof typeof imageLabels)[] /* keys 호출 결과를 이미지 역할 목록 값으로 사용한다 */
export type ConsoleRelease = { /* 업데이트 이력에서 사용할 ConsoleRelease 타입을 정의한다 */
  version: string /* 버전 항목에 대응하는 값을 지정한다 */
  source: string /* 원본 항목에 대응하는 값을 지정한다 */
  confirmed_at: string /* confirmed_at 항목에 대응하는 값을 지정한다 */
  images: Record<keyof typeof imageLabels, string> /* 이미지 목록 항목에 대응하는 값을 지정한다 */
} /* ConsoleRelease의 처리 범위를 닫는다 */

function isRelease(row: unknown): row is ConsoleRelease { /* 업데이트 이력에서 release 조건을 확인한다 */
  if (!row || typeof row !== 'object') return false /* 행 조건에 해당하면 여기서 결과를 반환한다 */
  const { version, source, confirmed_at, images } = row as Partial<ConsoleRelease> /* 업데이트 이력의 버전을 정한다 */
  return typeof version === 'string' && /^v\d+\.\d+\.\d+(-[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?$/.test(version) /* 업데이트 이력의 조건 충족 여부를 반환한다 */
    && typeof source === 'string' && /^[0-9a-f]{40}$/.test(source) /* string 조건도 함께 만족해야 한다 */
    && typeof confirmed_at === 'string' && Number.isFinite(Date.parse(confirmed_at)) /* typeof 조건도 함께 만족해야 한다 */
    && !!images && imageRoles.every(role => typeof images[role] === 'string' /* string 조건도 함께 만족해야 한다 */
      && /^ghcr\.io\/albatross-1\/albatross-mgmt-(web|api)@sha256:[0-9a-f]{64}$/.test(images[role])) /* 업데이트 이력 조건도 함께 만족해야 한다 */
} /* isRelease의 처리 범위를 닫는다 */

export function parseReleases(payload: unknown): ConsoleRelease[] { /* 업데이트 이력에서 releases을 해석한다 */
  if (!Array.isArray(payload) || payload.length > 20 || !payload.every(isRelease)) { /* Array.isArray 조건이 성립하지 않는 경우를 처리한다 */
    throw new Error('업데이트 기록을 확인할 수 없습니다.') /* 업데이트 이력 오류를 호출한 곳에 전달한다 */
  } /* parseReleases의 처리 범위를 닫는다 */
  return payload /* 전송 데이터를 호출부에 반환한다 */
} /* parseReleases의 처리 범위를 닫는다 */
