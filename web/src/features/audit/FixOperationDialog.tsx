import { LoaderCircle } from 'lucide-react' /* 조치 진행에 쓸 아이콘을 선택한다 */
import { useId } from 'react' /* 조치 진행에 필요한 React 기능을 불러온다 */
import type { ReactNode, RefObject } from 'react' /* react에서 타입 정보만 가져온다 */
import { Dialog } from '../../components/Dialog' /* 조치 진행에 필요한 Dialog 모듈을 불러온다 */
import { StatusMark } from '../../components/visuals' /* 조치 진행에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

export function FixStatus({ label, tone, spinning = false }: { label: string; tone: Tone; spinning?: boolean }) { /* 조치 진행의 FixStatus을 화면에 구성한다 */
  return <div className={`fix-status ${tone}`} role="status">{/* 조치 진행 영역을 배치한다 */}
    <StatusMark tone={tone} icon={spinning ? LoaderCircle : undefined} /><strong>{label}</strong>{/* 조치 진행에서 StatusMark을 렌더링한다 */}
  </div> /* 조치 진행 영역을 닫는다 */
} /* FixStatus의 처리 범위를 닫는다 */

export function FixConsent({ accepted, onChange }: { accepted: boolean; onChange: (accepted: boolean) => void }) { /* 조치 진행의 FixConsent을 화면에 구성한다 */
  return <label className="fix-consent">{/* 조치 진행 입력 안내를 배치한다 */}
    <input type="checkbox" checked={accepted} onChange={(event) => onChange(event.target.checked)} />{/* 조치 진행 입력란을 배치한다 */}
    <span>조치 영향을 확인하고 동의합니다.</span>{/* ‘조치 영향을 확인하고 동의합니다.’ 문구를 표시한다 */}
  </label> /* 조치 진행 입력 안내를 닫는다 */
} /* FixConsent의 처리 범위를 닫는다 */

export function FixOperationDialog({ dialog, title, nodeName, children, footer, awaitingDecision }: { /* 조치 진행의 FixOperationDialog을 화면에 구성한다 */
  dialog: RefObject<HTMLDialogElement | null> /* 대화상자 항목에 대응하는 값을 지정한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  nodeName: string /* 노드 이름 항목에 대응하는 값을 지정한다 */
  children: ReactNode /* children 항목에 대응하는 값을 지정한다 */
  footer?: ReactNode /* footer 항목에 대응하는 값을 지정한다 */
  awaitingDecision: boolean /* awaitingDecision 항목에 대응하는 값을 지정한다 */
}) { /* FixOperationDialog의 처리 단계를 마친다 */
  const titleId = useId() /* 조치 진행에서 제목 ID를 관리할 훅을 호출한다 */
  return <Dialog ref={dialog} className="fix-dialog" aria-labelledby={titleId}>{/* 조치 진행에서 Dialog을 렌더링한다 */}
    <header className="fix-dialog-head">{/* 조치 진행 머리글을 배치한다 */}
      <h2 id={titleId}>{title}</h2><p>{nodeName}</p>{/* 조치 진행 구역 제목을 배치한다 */}
    </header>{/* 조치 진행 머리글을 닫는다 */}
    <div className="fix-dialog-body">{children}</div>{/* 조치 진행 영역을 배치한다 */}
    <footer className="button-group fix-dialog-actions">{/* 조치 진행 바닥글을 배치한다 */}
      <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>{/* 조치 진행 작업 버튼을 화면에 배치한다 */}
        {awaitingDecision ? '취소' : '닫기'}{/* 표시 조건에 맞는 조치 진행 내용만 렌더링한다 */}
      </button>{/* 조치 진행 버튼을 닫는다 */}
      {footer}{/* footer을 화면에 표시한다 */}
    </footer>{/* 조치 진행 바닥글을 닫는다 */}
  </Dialog> /* 조치 진행 Dialog을 닫는다 */
} /* FixOperationDialog의 처리 범위를 닫는다 */
