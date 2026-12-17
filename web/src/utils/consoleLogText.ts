type LogText = { tool: string; run_id: string; text: string } /* 콘솔 출력에서 사용할 LogText 타입을 정의한다 */

const oldAnsibleStep = /^([\w-]+ · [\w-]+ · [\w-]+) · ([\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}) · (?:[\da-f]{40}|[\da-f]{64})$/i /* 콘솔 출력의 이전 Ansible 단계를 정한다 */

export function consoleLogText({ tool, run_id, text }: LogText) { /* 실행 ID, 문자열을 받아 콘솔 출력의 consoleLogText 작업을 처리한다 */
  const step = tool === 'ansible' ? oldAnsibleStep.exec(text) : null /* 단계 값을 결정할 조건을 비교한다 */
  return step && step[2] === run_id ? step[1] : text /* 콘솔 출력의 조건 충족 여부를 반환한다 */
} /* consoleLogText의 처리 범위를 닫는다 */
