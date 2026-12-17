import { useEffect, useState } from 'react' /* 탭 표시 상태에 필요한 React 기능을 불러온다 */
import { watchVisibility } from './polling' /* 탭 표시 상태에 필요한 polling 모듈을 불러온다 */

export function usePageVisible() { /* 탭 표시 상태에서 페이지 표시 여부를 관리한다 */
  const [visible, setVisible] = useState(() => !document.hidden) /* 표시 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 탭 표시 상태 상태와 외부 동작을 동기화한다 */
    const stop = watchVisibility(setVisible) /* watchVisibility 호출 결과를 stop 값으로 사용한다 */
    setVisible(!document.hidden) /* 표시 여부를 새 상태로 갱신한다 */
    return stop /* stop을 호출부에 반환한다 */
  }, []) /* 탭 표시 상태에서 같은 작업을 매번 다시 만들지 않는다 */
  return visible /* 표시 여부를 호출부에 반환한다 */
} /* usePageVisible의 처리 범위를 닫는다 */
