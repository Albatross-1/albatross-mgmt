export function paginate<T>(items: readonly T[], requestedPage: number, pageSize: number) { /* 항목 목록, 요청 페이지를 받아 페이지 이동의 paginate 작업을 처리한다 */
  const pages = Math.max(1, Math.ceil(items.length / pageSize)) /* 항목 수를 읽어 페이지 목록 계산에 쓴다 */
  const page = Math.min(pages - 1, Math.max(0, requestedPage)) /* min 호출 결과를 페이지 값으로 사용한다 */
  const first = page * pageSize /* 페이지 이동의 첫을 정한다 */
  return { page, pages, first, items: items.slice(first, first + pageSize) } /* 페이지 이동 처리 결과를 호출부에 반환한다 */
} /* paginate의 처리 범위를 닫는다 */
