import type { FixSnippet, FixSnippetLanguage } from '../audit/auditApi'

// CCE-DBMS 결과의 fix_snippet을 상세 화면의 "수정할 부분" 코드 블록으로 바꾼다.
// API가 형식과 비밀값을 이미 확인하지만, 화면도 세 필드만 꺼내 쓰고 형식이 틀리면 블록을 숨긴다.

export const commentMarks = { sql: '--', ini: '#', shell: '#', json: '//' } satisfies Record<FixSnippetLanguage, string>
export const languageLabels = { sql: 'SQL', ini: 'INI', shell: 'Shell', json: 'JSON' } satisfies Record<FixSnippetLanguage, string>

const caution = '주의!'

export type SnippetLine = {
  // comment: 주석만 있는 줄, code: 실행할 줄(끝에 주석이 붙을 수 있음)
  kind: 'comment' | 'code'
  code: string
  comment: string
  caution: boolean
}

export function fixSnippet(value: unknown): FixSnippet | null {
  if (!value || typeof value !== 'object') return null
  const { language, title, lines } = value as Record<string, unknown>
  if (typeof language !== 'string' || !(language in commentMarks)) return null
  if (typeof title !== 'string' || !title.trim()) return null
  if (!Array.isArray(lines) || !lines.length || !lines.every((line) => typeof line === 'string' && !/[\r\n]/.test(line))) return null
  return { language: language as FixSnippetLanguage, title, lines: [...lines] as string[] }
}

// CCE-DBMS가 실행 줄 끝에 붙이는 주석은 항상 "   <주석기호> 현재: …" 형식이다.
// 아무 위치의 -- 나 // 로 자르면 'http://…' 같은 값이 잘리므로 이 꼬리만 주석으로 본다.
function tailOf(language: FixSnippetLanguage) {
  return `   ${commentMarks[language]} 현재:`
}

export function snippetLines(snippet: FixSnippet): SnippetLine[] {
  const mark = commentMarks[snippet.language]
  const tail = tailOf(snippet.language)
  return snippet.lines.map((line) => {
    if (line.trimStart().startsWith(mark)) return { kind: 'comment', code: '', comment: line, caution: line.includes(caution) }
    const at = line.indexOf(tail)
    const code = at < 0 ? line : line.slice(0, at)
    const comment = at < 0 ? '' : line.slice(at)
    return { kind: 'code', code, comment, caution: comment.includes(caution) }
  })
}

// 복사할 텍스트: 주석 줄과 줄 끝 주석을 빼고 실행할 줄만 남긴다. JSON은 // 주석을 빼야 그대로 붙여 넣을 수 있다.
export function snippetCopyText(snippet: FixSnippet) {
  return snippetLines(snippet)
    .filter(({ kind }) => kind === 'code')
    .map(({ code }) => code.trimEnd())
    .filter((code) => code.trim())
    .join('\n')
}

export function sameSnippet(a: FixSnippet | null, b: FixSnippet | null) {
  if (!a || !b) return a === b
  return a.language === b.language && a.title === b.title && a.lines.length === b.lines.length
    && a.lines.every((line, index) => line === b.lines[index])
}

// 노드가 둘 이상이고 모든 노드의 조각이 같으면 첫(선택한) 노드에 한 번만 보여 준다.
// 하나라도 다르면 노드마다 보여 주고, 조각이 없는 노드는 블록을 숨긴다.
export function sharedSnippet(snippets: readonly (FixSnippet | null)[]) {
  const [first] = snippets
  return snippets.length > 1 && Boolean(first) && snippets.every((item) => sameSnippet(item, first))
}
