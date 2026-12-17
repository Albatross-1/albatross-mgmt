import { ChevronLeft, ChevronRight } from 'lucide-react' /* 기록 목록에 쓸 아이콘을 선택한다 */
import './recordPager.css' /* 기록 목록 화면에 recordPager.css 스타일을 적용한다 */

export function RecordPager({ label, page, pages, onPage }: { /* 기록 목록의 RecordPager을 화면에 구성한다 */
  label: string; page: number; pages: number; onPage: (page: number) => void /* 라벨 항목에 대응하는 값을 지정한다 */
}) { /* RecordPager의 처리 단계를 마친다 */
  if (pages < 2) return null /* 페이지 목록 조건에 해당하면 여기서 결과를 반환한다 */
  return <nav className="record-pager" aria-label={label}>{/* 기록 목록 탐색 메뉴를 배치한다 */}
    <button type="button" className="btn btn-outline ops-button" aria-label={`${label} 이전 페이지`} /* 기록 목록 작업 버튼을 화면에 배치한다 */
      disabled={page === 0} onClick={() => onPage(page - 1)}><ChevronLeft size={16} aria-hidden="true" /></button>{/* 기록 목록에서 조작을 막을 조건을 지정한다 */}
    <span role="status"><span className="visually-hidden">{label} 페이지 </span>{page + 1} / {pages}</span>{/* 라벨을 문구에 표시한다 */}
    <button type="button" className="btn btn-outline ops-button" aria-label={`${label} 다음 페이지`} /* 기록 목록 작업 버튼을 화면에 배치한다 */
      disabled={page + 1 === pages} onClick={() => onPage(page + 1)}><ChevronRight size={16} aria-hidden="true" /></button>{/* 기록 목록에서 조작을 막을 조건을 지정한다 */}
  </nav> /* 기록 목록 탐색 메뉴를 닫는다 */
} /* RecordPager의 처리 범위를 닫는다 */
