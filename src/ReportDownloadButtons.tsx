import { Download, FileSpreadsheet } from 'lucide-react'
import { useState } from 'react'
import type { ReportDocument } from './reportDocument'
import { exportReportHtml, exportReportXlsx } from './reportExports'

export function ReportDownloadButtons({ report }: { report: ReportDocument }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  async function exportExcel() {
    setBusy(true)
    setFailed(false)
    try {
      await exportReportXlsx(report)
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button className="btn btn-outline ops-button" type="button" onClick={() => exportReportHtml(report)}><Download size={16} aria-hidden="true" />HTML 받기</button>
      <button className="btn btn-outline ops-button" type="button" disabled={busy} onClick={() => void exportExcel()}>
        <FileSpreadsheet size={16} aria-hidden="true" />{busy ? 'Excel 생성 중' : 'Excel 받기'}
      </button>
      {failed && <span className="subtle" role="alert">Excel 파일을 생성하지 못했습니다.</span>}
    </>
  )
}
