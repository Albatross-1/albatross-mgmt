export function escapeHtml(value: string) { /* 값을 받아 보고서 저장의 escapeHtml 작업을 처리한다 */
  return value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]!) /* replace 호출 결과를 반환한다 */
} /* escapeHtml의 처리 범위를 닫는다 */

export function downloadHtml(name: string, html: string) { /* 보고서 저장에서 HTML을 내려받는다 */
  downloadFile(name, new Blob([html], { type: 'text/html;charset=utf-8' })) /* 보고서 저장에서 downloadFile를 호출한다 */
} /* downloadHtml의 처리 범위를 닫는다 */

export function downloadFile(name: string, file: Blob) { /* 보고서 저장에서 파일을 내려받는다 */
  const url = URL.createObjectURL(file) /* createObjectURL 호출 결과를 URL 값으로 사용한다 */
  const link = document.createElement('a') /* createElement 호출 결과를 연결 값으로 사용한다 */
  link.href = url /* 보고서 저장의 link.href을 정한다 */
  link.download = name /* 보고서 저장의 link.download를 정한다 */
  link.click() /* 보고서 저장에서 click을 호출한다 */
  window.setTimeout(() => URL.revokeObjectURL(url), 1000) /* 보고서 저장에서 setTimeout을 호출한다 */
} /* downloadFile의 처리 범위를 닫는다 */
