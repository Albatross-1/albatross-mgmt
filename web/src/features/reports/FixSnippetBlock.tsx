import { useId, useState } from 'react' /* 조치 예시에 필요한 React 기능을 불러온다 */
import { Check, Clipboard } from 'lucide-react' /* 조치 예시에 쓸 아이콘을 선택한다 */
import type { FixSnippet } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { languageLabels, snippetCopyText, snippetLines } from './fixSnippet.ts' /* 조치 예시에 필요한 fixSnippet.ts 모듈을 불러온다 */

// http로 연 관리 화면에서는 navigator.clipboard가 막히므로 선택 영역 복사로 한 번 더 시도한다.
async function writeClipboard(text: string, button: HTMLButtonElement) { /* 조치 예시에서 clipboard를 기록한다 */
  try { /* 조치 예시 작업 중 발생할 예외를 이 범위에서 처리한다 */
    await navigator.clipboard.writeText(text) /* 조치 예시에서 writeText을 호출한다 */
    return true /* 조치 예시 조건의 판정 결과를 참으로 반환한다 */
  } catch { /* 조치 예시에서 처리 중 발생한 오류를 받아 처리한다 */
    // 모달 바깥은 비활성화되므로 열린 상세 창 안에서 복사한다.
    if (!button.isConnected) return false /* button.isConnected 조건에 해당하면 여기서 결과를 반환한다 */
    const container = button.closest('dialog[open]') ?? document.body /* closest 호출 결과를 container 값으로 사용한다 */
    const area = document.createElement('textarea') /* createElement 호출 결과를 영역 값으로 사용한다 */
    area.value = text /* 조치 예시의 area.value를 정한다 */
    area.setAttribute('readonly', '') /* 조치 예시에서 setAttribute를 호출한다 */
    area.style.position = 'fixed' /* 조치 예시의 area.style.position을 정한다 */
    area.style.opacity = '0' /* 조치 예시의 area.style.opacity를 정한다 */
    container.append(area) /* container에 항목을 추가한다 */
    area.select() /* 조치 예시에서 select을 호출한다 */
    try { /* 조치 예시 작업 중 발생할 예외를 이 범위에서 처리한다 */
      return document.execCommand('copy') /* execCommand 호출 결과를 반환한다 */
    } catch { /* 조치 예시에서 처리 중 발생한 오류를 받아 처리한다 */
      return false /* 조치 예시 조건의 판정 결과를 거짓으로 반환한다 */
    } finally { /* 조치 예시 성공 여부와 관계없이 마무리한다 */
      area.remove() /* 영역을 목록에서 제거한다 */
      button.focus({ preventScroll: true }) /* 조치 예시에서 focus을 호출한다 */
    } /* writeClipboard의 처리 범위를 닫는다 */
  } /* writeClipboard의 처리 범위를 닫는다 */
} /* writeClipboard의 처리 범위를 닫는다 */

// sharedCount: 판정·현재 상태·수정할 부분이 모두 같은 노드 수(지금 노드 포함). differsLabel: 'db-c와 다름'처럼 다른 노드 안내.
export function FixSnippetBlock({ snippet, sharedCount, differsLabel }: { snippet: FixSnippet; sharedCount?: number; differsLabel?: string }) { /* 조치 예시의 FixSnippetBlock을 화면에 구성한다 */
  const [message, setMessage] = useState<{ ok: boolean; text: string }>() /* 메시지를 화면 상태로 두고 갱신 함수를 받는다 */
  const titleId = useId() /* 조치 예시에서 제목 ID를 관리할 훅을 호출한다 */
  const lines = snippetLines(snippet) /* snippetLines 호출 결과를 줄 목록 값으로 사용한다 */
  const copyText = snippetCopyText(snippet) /* snippetCopyText 호출 결과를 copyText 값으로 사용한다 */

  async function copy(button: HTMLButtonElement) { /* 버튼을 받아 조치 예시의 copy 작업을 처리한다 */
    const ok = await writeClipboard(copyText, button) /* 비동기 작업을 마친 뒤 ok을 받는다 */
    setMessage(ok ? { ok, text: '주석을 뺀 실행 줄을 복사했습니다.' } : { ok, text: '복사하지 못했습니다. 코드를 직접 선택하세요.' }) /* 메시지를 새 상태로 갱신한다 */
  } /* copy의 처리 범위를 닫는다 */

  return ( /* 조치 예시 처리 결과를 호출부에 반환한다 */
    <section className="check-snippet" aria-labelledby={titleId}>{/* 조치 예시 구역을 배치한다 */}
      <header className="check-snippet-head">{/* 조치 예시 머리글을 배치한다 */}
        <strong id={titleId}>수정할 부분</strong>{/* ‘수정할 부분’ 강조 문구를 표시한다 */}
        <span className="check-snippet-lang">{languageLabels[snippet.language]}</span>{/* 조치 예시 문구를 배치한다 */}
        {sharedCount && sharedCount > 1 ? <small>노드 {sharedCount}대 공통</small> : null}{/* 표시 조건에 맞는 조치 예시 내용만 렌더링한다 */}
        {differsLabel ? <strong className="check-differs">{differsLabel}</strong> : null}{/* 표시 조건에 맞는 조치 예시 내용만 렌더링한다 */}
        {copyText /* copyText을 FixSnippetBlock 처리에 사용한다 */
          ? <button type="button" className="btn btn-text ops-button" onClick={(event) => void copy(event.currentTarget)} aria-label="수정할 부분의 실행 줄 복사">{/* 조치 예시 조건이 참일 때 사용할 값을 정한다 */}
            {message?.ok ? <Check size={15} aria-hidden="true" /> : <Clipboard size={15} aria-hidden="true" />}복사
          </button> /* 1행 메시지, 크기를 조치 예시 본문에 포함한다 · 조치 예시 버튼을 닫는다 */
          : <small className="check-snippet-nocopy">주석만 있어 복사할 줄이 없습니다.</small>}{/* 조치 예시 조건이 거짓일 때 사용할 값을 정한다 */}
      </header>{/* 조치 예시 머리글을 닫는다 */}
      <p className="check-snippet-title">{snippet.title}</p>{/* snippet.title를 문단에 표시한다 */}
      <pre className="check-snippet-code"><code>{lines.map((line, index) => ( /* 조치 예시 줄바꿈을 유지하는 본문을 배치한다 */
        <span key={index} className={line.kind === 'comment' ? (line.caution ? 'snippet-caution' : 'snippet-comment') : 'snippet-code'}>{/* 조치 예시 문구를 배치한다 */}
          {line.kind === 'code' ? <>{line.code}{line.comment && <span className={line.caution ? 'snippet-caution' : 'snippet-comment'}>{line.comment}</span>}</> : line.comment}{/* 표시 조건에 맞는 조치 예시 내용만 렌더링한다 */}
        </span> /* 조치 예시 문구를 닫는다 */
      ))}</code></pre>{/* 코드를 FixSnippetBlock 처리에 사용한다 */}
      {message && <small role="status" className={message.ok ? 'check-snippet-copied' : 'check-snippet-failed'}>{message.text}</small>}{/* 표시 조건에 맞는 조치 예시 내용만 렌더링한다 */}
    </section> /* 조치 예시 구역을 닫는다 */
  ) /* FixSnippetBlock의 인수 구성을 마친다 */
} /* FixSnippetBlock의 처리 범위를 닫는다 */
