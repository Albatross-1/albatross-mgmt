import { FixConsent } from './FixOperationDialog' /* 조치 확인에 필요한 FixOperationDialog 모듈을 불러온다 */
import { ConfirmDialog } from '../../components/Dialog' /* 조치 확인에 필요한 Dialog 모듈을 불러온다 */
import { useId, useRef, useState } from 'react' /* 조치 확인에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */

export function FixConfirm({ title, trigger, children, consent, disabled, onConfirm }: { /* 조치 확인의 FixConfirm을 화면에 구성한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  trigger: ReactNode /* 계기 항목에 대응하는 값을 지정한다 */
  children: ReactNode /* children 항목에 대응하는 값을 지정한다 */
  consent?: boolean /* consent 항목에 대응하는 값을 지정한다 */
  disabled?: boolean /* 비활성 상태 항목에 대응하는 값을 지정한다 */
  onConfirm: (consent: boolean) => void /* onConfirm 호출에 필요한 인수를 정한다 */
}) { /* FixConfirm의 처리 단계를 마친다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const titleId = useId() /* 조치 확인에서 제목 ID를 관리할 훅을 호출한다 */
  const [accepted, setAccepted] = useState(false) /* 접수를 화면 상태로 두고 갱신 함수를 받는다 */
  return <>{/* 조치 확인에 표시할 요소를 반환한다 */}
    <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => { /* 조치 확인 작업 버튼을 화면에 배치한다 */
      setAccepted(false) /* 접수를 새 상태로 갱신한다 */
      dialog.current?.showModal() /* 대화상자를 FixConfirm 처리에 사용한다 */
    }}>{trigger}</button>{/* FixConfirm의 처리 단계를 마친다 */}
    <ConfirmDialog dialog={dialog} titleId={titleId} title={title} confirmLabel="확인" /* 조치 확인에서 ConfirmDialog을 렌더링한다 */
      className="fix-dialog" disabled={disabled || (consent && !accepted)} onConfirm={() => { /* 조치 확인에서 현재 상태에 맞는 CSS 클래스를 정한다 */
        if (disabled || (consent && !accepted)) return /* 비활성 상태 조건에 따라 조치 확인 처리를 나눈다 */
        dialog.current?.close() /* 대화상자를 FixConfirm 처리에 사용한다 */
        onConfirm(accepted) /* 조치 확인에서 onConfirm을 호출한다 */
      }}>{/* FixConfirm의 처리 범위를 닫는다 */}
      {children}{/* children을 화면에 표시한다 */}
      {consent && <FixConsent accepted={accepted} onChange={setAccepted} />}{/* 표시 조건에 맞는 조치 확인 내용만 렌더링한다 */}
    </ConfirmDialog>{/* 조치 확인 ConfirmDialog을 닫는다 */}
  </> /* 조치 확인에서 여러 요소를 추가 태그 없이 묶는다 */
} /* FixConfirm의 처리 범위를 닫는다 */
