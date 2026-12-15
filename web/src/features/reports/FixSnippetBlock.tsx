import { useId, useState } from 'react'
import { Check, Clipboard } from 'lucide-react'
import type { FixSnippet } from '../audit/auditApi'
import { languageLabels, snippetCopyText, snippetLines } from './fixSnippet.ts'

// http로 연 관리 화면에서는 navigator.clipboard가 막히므로 선택 영역 복사로 한 번 더 시도한다.
async function writeClipboard(text: string, button: HTMLButtonElement) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    // 모달 바깥은 비활성화되므로 열린 상세 창 안에서 복사한다.
    if (!button.isConnected) return false
    const container = button.closest('dialog[open]') ?? document.body
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    container.append(area)
    area.select()
    try {
      return document.execCommand('copy')
    } catch {
      return false
    } finally {
      area.remove()
      button.focus({ preventScroll: true })
    }
  }
}

// sharedCount: 판정·현재 상태·수정할 부분이 모두 같은 노드 수(지금 노드 포함). differsLabel: 'db-c와 다름'처럼 다른 노드 안내.
export function FixSnippetBlock({ snippet, sharedCount, differsLabel }: { snippet: FixSnippet; sharedCount?: number; differsLabel?: string }) {
  const [message, setMessage] = useState<{ ok: boolean; text: string }>()
  const titleId = useId()
  const lines = snippetLines(snippet)
  const copyText = snippetCopyText(snippet)

  async function copy(button: HTMLButtonElement) {
    const ok = await writeClipboard(copyText, button)
    setMessage(ok ? { ok, text: '주석을 뺀 실행 줄을 복사했습니다.' } : { ok, text: '복사하지 못했습니다. 코드를 직접 선택하세요.' })
  }

  return (
    <section className="check-snippet" aria-labelledby={titleId}>
      <header className="check-snippet-head">
        <strong id={titleId}>수정할 부분</strong>
        <span className="check-snippet-lang">{languageLabels[snippet.language]}</span>
        {sharedCount && sharedCount > 1 ? <small>노드 {sharedCount}대 공통</small> : null}
        {differsLabel ? <strong className="check-differs">{differsLabel}</strong> : null}
        {copyText
          ? <button type="button" className="btn btn-text ops-button" onClick={(event) => void copy(event.currentTarget)} aria-label="수정할 부분의 실행 줄 복사">
            {message?.ok ? <Check size={15} aria-hidden="true" /> : <Clipboard size={15} aria-hidden="true" />}복사
          </button>
          : <small className="check-snippet-nocopy">주석만 있어 복사할 줄이 없습니다.</small>}
      </header>
      <p className="check-snippet-title">{snippet.title}</p>
      <pre className="check-snippet-code"><code>{lines.map((line, index) => (
        <span key={index} className={line.kind === 'comment' ? (line.caution ? 'snippet-caution' : 'snippet-comment') : 'snippet-code'}>
          {line.kind === 'code' ? <>{line.code}{line.comment && <span className={line.caution ? 'snippet-caution' : 'snippet-comment'}>{line.comment}</span>}</> : line.comment}
        </span>
      ))}</code></pre>
      {message && <small role="status" className={message.ok ? 'check-snippet-copied' : 'check-snippet-failed'}>{message.text}</small>}
    </section>
  )
}
