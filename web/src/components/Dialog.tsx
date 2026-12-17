import type { ComponentPropsWithRef, ReactNode, RefObject } from 'react' /* react에서 타입 정보만 가져온다 */

type DialogProps = ComponentPropsWithRef<'dialog'> & { dismissBlocked?: boolean } /* 대화상자에서 사용할 DialogProps 타입을 정의한다 */

// Keep the native focus trap and restore focus to the opener. Escape belongs to
// the top dialog, including when a drawer is listening for the same key.
export function Dialog({ dismissBlocked, onCancel, onKeyDown, ...props }: DialogProps) { /* 대화상자의 Dialog을 화면에 구성한다 */
  return <dialog {...props} /* 대화상자 대화상자를 배치한다 */
    onKeyDown={(event) => { /* 대화상자에서 키보드 입력을 처리한다 */
      if (event.key === 'Escape') event.stopPropagation() /* event.key 값이 비교 기준과 일치하는지 확인한다 */
      onKeyDown?.(event) /* 대화상자에서 키보드 입력을 처리한다 */
    }} /* Dialog의 처리 범위를 닫는다 */
    onCancel={(event) => { /* onCancel을 하위 컴포넌트에 전달한다 */
      if (dismissBlocked) event.preventDefault() /* dismissBlocked 조건에 따라 대화상자 처리를 나눈다 */
      else onCancel?.(event) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
    }} /> /* Dialog의 처리 범위를 닫는다 */
} /* Dialog의 처리 범위를 닫는다 */

type ConfirmProps = { /* 대화상자에서 사용할 ConfirmProps 타입을 정의한다 */
  dialog: RefObject<HTMLDialogElement | null> /* 대화상자 항목에 대응하는 값을 지정한다 */
  titleId: string /* 제목 ID 항목에 대응하는 값을 지정한다 */
  title: string /* 제목 항목에 대응하는 값을 지정한다 */
  children: ReactNode /* children 항목에 대응하는 값을 지정한다 */
  confirmLabel: string /* confirmLabel 항목에 대응하는 값을 지정한다 */
  disabled?: boolean /* 비활성 상태 항목에 대응하는 값을 지정한다 */
  onConfirm: () => void /* onConfirm 호출에 필요한 인수를 정한다 */
  onClose?: () => void /* onClose 호출에 필요한 인수를 정한다 */
  className?: string /* 대화상자에서 현재 상태에 맞는 CSS 클래스를 정한다 */
  descriptionId?: string /* 설명 ID 항목에 대응하는 값을 지정한다 */
  danger?: boolean /* danger 항목에 대응하는 값을 지정한다 */
} /* ConfirmProps의 처리 범위를 닫는다 */

export function ConfirmDialog({ dialog, titleId, title, children, confirmLabel, disabled, /* 대화상자에서 대화상자를 확인한다 */
  onConfirm, onClose, className, descriptionId, danger }: ConfirmProps) { /* onConfirm을 관련 항목에 포함한다 */
  const Heading = danger ? 'h3' : 'h2' /* 조건에 맞춰 Heading을 선택한다 */
  return <Dialog ref={dialog} className={className} role={danger ? 'alertdialog' : undefined} /* 대화상자에서 Dialog을 렌더링한다 */
    aria-labelledby={titleId} aria-describedby={descriptionId} onClose={onClose}>{/* 대화상자에서 보조 기기가 읽을 이름을 지정한다 */}
    <Heading id={titleId}>{title}</Heading>{/* 대화상자에서 Heading을 렌더링한다 */}
    {children}{/* children을 화면에 표시한다 */}
    <div className={danger ? 'inventory-actions' : 'button-group'}>{/* 대화상자 영역을 배치한다 */}
      <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>취소</button>{/* ‘취소’ 버튼을 표시한다 */}
      <button type="button" className={danger ? 'btn btn-danger ops-button' : 'btn btn-solid ops-button'} /* 대화상자 작업 버튼을 화면에 배치한다 */
        disabled={disabled} onClick={onConfirm}>{confirmLabel}</button>{/* 대화상자에서 조작을 막을 조건을 지정한다 */}
    </div>{/* 대화상자 영역을 닫는다 */}
  </Dialog> /* 대화상자 Dialog을 닫는다 */
} /* ConfirmDialog의 처리 범위를 닫는다 */
