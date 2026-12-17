import { Download, FileSpreadsheet } from 'lucide-react' /* 보고서 내려받기에 쓸 아이콘을 선택한다 */
import { useState } from 'react' /* 보고서 내려받기에 필요한 React 기능을 불러온다 */
import type { ReportDocument } from './reportDocument' /* reportDocument에서 타입 정보만 가져온다 */
import { exportReportHtml, exportReportXlsx } from './reportExports' /* 보고서 내려받기에 필요한 reportExports 모듈을 불러온다 */

export function ReportDownloadButtons({ report }: { report: ReportDocument }) { /* 보고서 내려받기의 ReportDownloadButtons을 화면에 구성한다 */
  return <DownloadButtons onHtml={() => exportReportHtml(report)} onXlsx={() => exportReportXlsx(report)} /> /* 보고서 내려받기에서 DownloadButtons을 렌더링한다 */
} /* ReportDownloadButtons의 처리 범위를 닫는다 */

export function DownloadButtons({ onHtml, onXlsx, primaryExcel = false }: { onHtml: () => void; onXlsx: () => Promise<void>; primaryExcel?: boolean }) { /* 보고서 내려받기의 DownloadButtons을 화면에 구성한다 */
  const [busy, setBusy] = useState(false) /* 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [failed, setFailed] = useState(false) /* 실패를 화면 상태로 두고 갱신 함수를 받는다 */

  async function exportExcel() { /* 보고서 내려받기에서 excel을 내보낸다 */
    setBusy(true) /* 작업 진행 여부를 새 상태로 갱신한다 */
    setFailed(false) /* 실패를 새 상태로 갱신한다 */
    try { /* 보고서 내려받기 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await onXlsx() /* 보고서 내려받기에서 onXlsx을 호출한다 */
    } catch { /* 보고서 내려받기에서 처리 중 발생한 오류를 받아 처리한다 */
      setFailed(true) /* 실패를 새 상태로 갱신한다 */
    } finally { /* 보고서 내려받기 성공 여부와 관계없이 마무리한다 */
      setBusy(false) /* 작업 진행 여부를 새 상태로 갱신한다 */
    } /* exportExcel의 처리 범위를 닫는다 */
  } /* exportExcel의 처리 범위를 닫는다 */

  return ( /* 보고서 내려받기 처리 결과를 호출부에 반환한다 */
    <>{/* 보고서 내려받기에서 여러 요소를 추가 태그 없이 묶는다 */}
      <button className="btn btn-outline ops-button" type="button" onClick={onHtml}><Download size={16} aria-hidden="true" />HTML 받기</button>{/* 보고서 내려받기 작업 버튼을 화면에 배치한다 */}
      <button className={`btn ${primaryExcel ? 'btn-solid' : 'btn-outline'} ops-button`} type="button" disabled={busy} onClick={() => void exportExcel()}>{/* 보고서 내려받기 작업 버튼을 화면에 배치한다 */}
        <FileSpreadsheet size={16} aria-hidden="true" />{busy ? 'Excel 생성 중' : 'Excel 받기'}{/* 보고서 내려받기의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      </button>{/* 보고서 내려받기 버튼을 닫는다 */}
      {failed && <span className="subtle" role="alert">Excel 파일을 생성하지 못했습니다.</span>}{/* 표시 조건에 맞는 보고서 내려받기 내용만 렌더링한다 */}
    </> /* 보고서 내려받기에서 여러 요소를 추가 태그 없이 묶는다 */
  ) /* DownloadButtons의 인수 구성을 마친다 */
} /* DownloadButtons의 처리 범위를 닫는다 */
