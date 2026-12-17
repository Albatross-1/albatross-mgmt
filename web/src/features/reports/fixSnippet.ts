import type { FixSnippet, FixSnippetLanguage } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */

// CCE-DBMS 결과의 fix_snippet을 상세 화면의 "수정할 부분" 코드 블록으로 바꾼다.
// API가 형식과 비밀값을 이미 확인하지만, 화면도 세 필드만 꺼내 쓰고 형식이 틀리면 블록을 숨긴다.

export const commentMarks = { sql: '--', ini: '#', shell: '#', json: '//' } satisfies Record<FixSnippetLanguage, string> /* 조치 예시의 commentMarks을 정한다 */
export const languageLabels = { sql: 'SQL', ini: 'INI', shell: 'Shell', json: 'JSON' } satisfies Record<FixSnippetLanguage, string> /* 조치 예시의 languageLabels을 정한다 */

const caution = '주의!' /* 조치 예시의 caution을 정한다 */

export type SnippetLine = { /* 조치 예시에서 사용할 SnippetLine 타입을 정의한다 */
  // comment: 주석만 있는 줄, code: 실행할 줄(끝에 주석이 붙을 수 있음)
  kind: 'comment' | 'code' /* 유형 항목에 대응하는 값을 지정한다 */
  code: string /* 코드 항목에 대응하는 값을 지정한다 */
  comment: string /* comment 항목에 대응하는 값을 지정한다 */
  caution: boolean /* caution 항목에 대응하는 값을 지정한다 */
} /* SnippetLine의 처리 범위를 닫는다 */

export function fixSnippet(value: unknown): FixSnippet | null { /* 값을 받아 조치 예시의 fixSnippet 작업을 처리한다 */
  if (!value || typeof value !== 'object') return null /* 값 조건에 해당하면 여기서 결과를 반환한다 */
  const { language, title, lines } = value as Record<string, unknown> /* 조치 예시의 language를 정한다 */
  if (typeof language !== 'string' || !(language in commentMarks)) return null /* 조치 예시에서 값의 자료형이 맞는지 확인한다 */
  if (typeof title !== 'string' || !title.trim()) return null /* 조치 예시에서 값의 자료형이 맞는지 확인한다 */
  if (!Array.isArray(lines) || !lines.length || !lines.every((line) => typeof line === 'string' && !/[\r\n]/.test(line))) return null /* Array.isArray 조건에 해당하면 여기서 결과를 반환한다 */
  return { language: language as FixSnippetLanguage, title, lines: [...lines] as string[] } /* 조치 예시 처리 결과를 호출부에 반환한다 */
} /* fixSnippet의 처리 범위를 닫는다 */

// CCE-DBMS가 실행 줄 끝에 붙이는 주석은 항상 "   <주석기호> 현재: …" 형식이다.
// 아무 위치의 -- 나 // 로 자르면 'http://…' 같은 값이 잘리므로 이 꼬리만 주석으로 본다.
function tailOf(language: FixSnippetLanguage) { /* language를 받아 조치 예시의 tailOf 작업을 처리한다 */
  return `   ${commentMarks[language]} 현재:` /* 조치 예시 처리 결과를 호출부에 반환한다 */
} /* tailOf의 처리 범위를 닫는다 */

export function snippetLines(snippet: FixSnippet): SnippetLine[] { /* snippet을 받아 조치 예시의 snippetLines 작업을 처리한다 */
  const mark = commentMarks[snippet.language] /* 지정한 위치에서 mark을 읽는다 */
  const tail = tailOf(snippet.language) /* tailOf 호출 결과를 tail 값으로 사용한다 */
  return snippet.lines.map((line) => { /* map 호출 결과를 반환한다 */
    if (line.trimStart().startsWith(mark)) return { kind: 'comment', code: '', comment: line, caution: line.includes(caution) } /* line.trimStart 조건에 해당하면 여기서 결과를 반환한다 */
    const at = line.indexOf(tail) /* indexOf 호출 결과를 시각 값으로 사용한다 */
    const code = at < 0 ? line : line.slice(0, at) /* 코드 값을 결정할 조건을 비교한다 */
    const comment = at < 0 ? '' : line.slice(at) /* comment 값을 결정할 조건을 비교한다 */
    return { kind: 'code', code, comment, caution: comment.includes(caution) } /* 조치 예시 처리 결과를 호출부에 반환한다 */
  }) /* snippetLines의 처리 범위를 닫는다 */
} /* snippetLines의 처리 범위를 닫는다 */

// 복사할 텍스트: 주석 줄과 줄 끝 주석을 빼고 실행할 줄만 남긴다. JSON은 // 주석을 빼야 그대로 붙여 넣을 수 있다.
export function snippetCopyText(snippet: FixSnippet) { /* snippet을 받아 조치 예시의 snippetCopyText 작업을 처리한다 */
  return snippetLines(snippet) /* snippetLines 호출 결과를 반환한다 */
    .filter(({ kind }) => kind === 'code') /* 조치 예시에서 filter을 호출한다 */
    .map(({ code }) => code.trimEnd()) /* 조치 예시에서 map을 호출한다 */
    .filter((code) => code.trim()) /* 조치 예시에서 filter을 호출한다 */
    .join('\n') /* 조치 예시에서 join을 호출한다 */
} /* snippetCopyText의 처리 범위를 닫는다 */

export function sameSnippet(a: FixSnippet | null, b: FixSnippet | null) { /* a, b를 받아 조치 예시의 sameSnippet 작업을 처리한다 */
  if (!a || !b) return a === b /* a 조건에 해당하면 여기서 결과를 반환한다 */
  return a.language === b.language && a.title === b.title && a.lines.length === b.lines.length /* 조치 예시의 조건 충족 여부를 반환한다 */
    && a.lines.every((line, index) => line === b.lines[index]) /* a.lines.every 조건도 함께 만족해야 한다 */
} /* sameSnippet의 처리 범위를 닫는다 */
