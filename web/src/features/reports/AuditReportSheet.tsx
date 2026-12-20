import type { ColDef } from 'ag-grid-community' /* ag-grid-community에서 타입 정보만 가져온다 */
import type { CustomCellRendererProps } from 'ag-grid-react' /* ag-grid-react에서 타입 정보만 가져온다 */
import { ChevronRight, CircleAlert, Clipboard, ClipboardCheck, FileText, ListChecks, Search, Server, Wrench, X } from 'lucide-react' /* 점검 보고서에 쓸 아이콘을 선택한다 */
import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react' /* 점검 보고서에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { RecordPager } from '../../components/RecordPager' /* 점검 보고서에 필요한 RecordPager 모듈을 불러온다 */
import { paginate } from '../../components/pagination' /* 점검 보고서에 필요한 pagination 모듈을 불러온다 */
import { Dialog } from '../../components/Dialog' /* 점검 보고서에 필요한 Dialog 모듈을 불러온다 */
import { DataGrid } from '../../components/DataGrid' /* 점검 보고서에 필요한 DataGrid 모듈을 불러온다 */
import type { Verdict } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { assessmentLabels, counts, displayedVerdict, findingSummary, isWeb16, itemAction, itemAssessment, itemCategory, itemCode, itemMethod, itemRecheck, itemSource, remedyCommand, reportGroups, verdicts } from './reportDocument' /* 점검 보고서에 필요한 reportDocument 모듈을 불러온다 */
import type { ReportDocument, ReportRow } from './reportDocument' /* reportDocument에서 타입 정보만 가져온다 */
import { formatDateTime } from '../../utils/time' /* 점검 보고서에 필요한 time 모듈을 불러온다 */
import { StatusMark } from '../../components/visuals' /* 점검 보고서에 필요한 visuals 모듈을 불러온다 */
import { CheckObservations } from './CheckObservations.tsx' /* 점검 보고서에 필요한 CheckObservations.tsx 모듈을 불러온다 */
import { observationScope } from './checkObservations' /* 점검 보고서에 필요한 checkObservations 모듈을 불러온다 */
import type { NodeReport, NodeScope, PeerFailure } from './checkObservations' /* checkObservations에서 타입 정보만 가져온다 */
import '../../reportSheet.css' /* 점검 보고서 화면에 reportSheet.css 스타일을 적용한다 */

function VerdictBadge({ row }: { row: ReportRow }) { /* 점검 보고서의 VerdictBadge를 화면에 구성한다 */
  const { label, tone } = displayedVerdict(row) /* displayedVerdict 호출 결과를 라벨 값으로 사용한다 */
  return <span className={`badge tag ${tone}`}><StatusMark tone={tone} />{label}</span> /* 라벨을 문구에 표시한다 */
} /* VerdictBadge의 처리 범위를 닫는다 */

const resultColumns: ColDef<ReportRow>[] = [ /* 점검 보고서의 결과 열 목록을 정한다 */
  { headerName: '코드', width: 108, minWidth: 98, cellClass: 'mono', valueGetter: ({ data }) => data && itemCode(data) }, /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
  { field: 'title', headerName: '점검 항목', flex: 1, minWidth: 160 }, /* ‘점검 항목’ 문구를 점검 보고서에 포함한다 */
  { headerName: '중요도', width: 80, minWidth: 74, valueGetter: ({ data }) => data?.guide?.severity ?? '—' }, /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
  { /* 점검 보고서 처리에 필요한 값을 이어서 지정한다 */
    headerName: '판정', width: 126, minWidth: 122, valueGetter: ({ data }) => data && displayedVerdict(data).label, /* 헤더 이름 값에 표시할 문구를 연결한다 */
    cellRenderer: ({ data }: CustomCellRendererProps<ReportRow>) => data ? <VerdictBadge row={data} /> : null, /* cellRenderer 호출에 필요한 인수를 정한다 */
  }, /* 점검 보고서의 처리 범위를 닫는다 */
  { /* 점검 보고서 처리에 필요한 값을 이어서 지정한다 */
    headerName: '', width: 95, sortable: false, resizable: false, /* 헤더 이름 항목에 대응하는 값을 지정한다 */
    cellRenderer: ({ data }: CustomCellRendererProps<ReportRow>) => data && /* cellRenderer 호출에 필요한 인수를 정한다 */
      <span className="report-open-detail">상세 보기<ChevronRight size={15} aria-hidden="true" /></span>, /* ‘상세 보기’ 문구를 표시한다 */
  }, /* 점검 보고서의 처리 범위를 닫는다 */
] /* 점검 보고서의 값 구성을 마친다 */

const mobilePageSize = 5 /* 점검 보고서의 mobilePageSize를 정한다 */

const sheets = [ /* 점검 보고서의 sheets을 정한다 */
  { id: 'summary', label: '종합 결과', icon: FileText }, /* ‘종합 결과’ 문구를 점검 보고서에 포함한다 */
  { id: 'assets', label: '자산목록', icon: Server }, /* ‘자산목록’ 문구를 점검 보고서에 포함한다 */
  { id: 'details', label: '상세 결과', icon: ListChecks }, /* ‘상세 결과’ 문구를 점검 보고서에 포함한다 */
] as const /* const을 점검 보고서 처리에 사용한다 */
type Sheet = typeof sheets[number]['id'] /* 점검 보고서에서 사용할 Sheet 타입을 정의한다 */
type ReportFilter = Verdict | 'all' | 'not_applicable' /* 점검 보고서에서 사용할 ReportFilter 타입을 정의한다 */

const filters: { id: ReportFilter; label: string }[] = [ /* 점검 보고서의 filters을 정한다 */
  { id: 'all', label: '전체 항목' }, /* ‘전체 항목’ 문구를 점검 보고서에 포함한다 */
  { id: 'pass', label: verdicts.pass.label }, /* pass을 점검 보고서 처리에 사용한다 */
  { id: 'fail', label: verdicts.fail.label }, /* fail을 점검 보고서 처리에 사용한다 */
  { id: 'unknown', label: verdicts.unknown.label }, /* 미확인을 점검 보고서 처리에 사용한다 */
  { id: 'not_applicable', label: assessmentLabels.not_applicable }, /* not_applicable를 점검 보고서 처리에 사용한다 */
] /* 점검 보고서의 값 구성을 마친다 */

export function ReportDetail({ row, assetName, fixAction, observations, onClose }: { /* 점검 보고서의 ReportDetail을 화면에 구성한다 */
  onClose: () => void /* onClose 호출에 필요한 인수를 정한다 */
  row: ReportRow; assetName?: string; fixAction?: ReactNode; observations?: NodeScope /* 행 항목에 대응하는 값을 지정한다 */
}) { /* ReportDetail의 처리 단계를 마친다 */
  const summary = findingSummary(row) /* findingSummary 호출 결과를 요약 값으로 사용한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const titleId = useId() /* 점검 보고서에서 제목 ID를 관리할 훅을 호출한다 */
  useLayoutEffect(() => { /* 점검 보고서 상태와 외부 동작을 동기화한다 */
    dialog.current?.showModal() /* 대화상자를 ReportDetail 처리에 사용한다 */
  }, []) /* 점검 보고서에서 같은 작업을 매번 다시 만들지 않는다 */
  const EvidenceIcon = row.status === 'fail' ? CircleAlert : FileText /* 판정 근거 아이콘 값을 결정할 조건을 비교한다 */
  const [copied, setCopied] = useState<'plan' | 'apply'>() /* copied를 화면 상태로 두고 갱신 함수를 받는다 */
  const [copyFailed, setCopyFailed] = useState(false) /* copyFailed를 화면 상태로 두고 갱신 함수를 받는다 */
  const plan = row.status === 'fail' && !fixAction ? remedyCommand(row) : undefined /* 계획 값을 결정할 조건을 비교한다 */
  const apply = row.status === 'fail' && !fixAction ? remedyCommand(row, true) : undefined /* apply 값을 결정할 조건을 비교한다 */

  async function copy(command: string, kind: 'plan' | 'apply') { /* 명령, 유형을 받아 점검 보고서의 copy 작업을 처리한다 */
    setCopyFailed(false) /* CopyFailed를 새 상태로 갱신한다 */
    try { /* 점검 보고서 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await navigator.clipboard.writeText(command) /* 점검 보고서에서 writeText을 호출한다 */
      setCopied(kind) /* Copied를 새 상태로 갱신한다 */
    } catch { /* 점검 보고서에서 처리 중 발생한 오류를 받아 처리한다 */
      setCopyFailed(true) /* CopyFailed를 새 상태로 갱신한다 */
    } /* copy의 처리 범위를 닫는다 */
  } /* copy의 처리 범위를 닫는다 */

  return ( /* 점검 보고서 처리 결과를 호출부에 반환한다 */
    <Dialog ref={dialog} className="report-detail" aria-labelledby={titleId} /* 점검 보고서에서 Dialog을 렌더링한다 */
      onClose={(event) => { if (event.target === event.currentTarget) onClose() }}>{/* onClose를 하위 컴포넌트에 전달한다 */}
      <header className="report-detail-head">{/* 점검 보고서 머리글을 배치한다 */}
        <div className="report-detail-top">{/* 점검 보고서 영역을 배치한다 */}
          <div className="report-detail-meta">{/* 점검 보고서 영역을 배치한다 */}
            <VerdictBadge row={row} />{/* 점검 보고서에서 VerdictBadge를 렌더링한다 */}
            <code className="report-control">{itemCode(row)}</code>{/* 점검 보고서 코드 표시를 배치한다 */}
            {row.guide?.severity && <span className="report-severity">중요도 {row.guide.severity}</span>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
          </div>{/* 점검 보고서 영역을 닫는다 */}
          <button type="button" className="btn btn-text ops-button report-detail-close" autoFocus /* 점검 보고서 작업 버튼을 화면에 배치한다 */
            onClick={() => dialog.current?.close()} aria-label="상세 결과 닫기"><X size={20} aria-hidden="true" /></button>{/* 점검 보고서에서 클릭할 때 처리할 작업을 연결한다 */}
        </div>{/* 점검 보고서 영역을 닫는다 */}
        <h3 id={titleId}>{row.title}</h3>{/* 점검 보고서 항목 제목을 배치한다 */}
        {assetName && <span className="report-detail-asset">{assetName}</span>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
      </header>{/* 점검 보고서 머리글을 닫는다 */}
      <div className="report-reading">{/* 점검 보고서 영역을 배치한다 */}
        <dl className="report-facts">{/* 점검 보고서 설명 목록을 배치한다 */}
          <div className={'report-finding ' + displayedVerdict(row).tone}>{/* 점검 보고서 영역을 배치한다 */}
            <dt><EvidenceIcon size={16} aria-hidden="true" />{summary.label}</dt>{/* 점검 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            <dd className="report-observation">{summary.evidence}</dd>{/* summary.evidence를 항목값에 표시한다 */}
          </div>{/* 점검 보고서 영역을 닫는다 */}
        </dl>{/* 점검 보고서 설명 목록을 닫는다 */}
        <CheckObservations scope={observations} />{/* 점검 보고서에서 CheckObservations을 렌더링한다 */}
        <dl className="report-facts report-facts-after">{/* 점검 보고서 설명 목록을 배치한다 */}
          {summary.remedy && <div>{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            <dt><Wrench size={16} aria-hidden="true" />조치 방법</dt>{/* ‘조치 방법’ 항목명을 표시한다 */}
            <dd>{summary.remedy}</dd>{/* summary.remedy를 항목값에 표시한다 */}
          </div>}{/* 점검 보고서 영역을 닫는다 */}
          {summary.check && <div>{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            <dt><ClipboardCheck size={16} aria-hidden="true" />확인 방법</dt>{/* ‘확인 방법’ 항목명을 표시한다 */}
            <dd>{summary.check}</dd>{/* summary.check을 항목값에 표시한다 */}
          </div>}{/* 점검 보고서 영역을 닫는다 */}
        </dl>{/* 점검 보고서 설명 목록을 닫는다 */}
        <details className="report-more">{/* 점검 보고서 상세 영역을 배치한다 */}
          <summary>점검 기준과 출처</summary>{/* ‘점검 기준과 출처’ 펼침 제목을 표시한다 */}
          <dl className="report-extra">{/* 점검 보고서 설명 목록을 배치한다 */}
            <div><dt>점검 범위</dt><dd>{row.scope} · {itemCategory(row)}</dd></div>{/* ‘점검 범위’ 영역을 표시한다 */}
            {itemAssessment(row) && <div><dt>판정 방식</dt><dd>{itemMethod(row)}</dd></div>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            {row.guide && !summary.check && <div><dt>점검 기준</dt><dd>{row.guide.check}</dd></div>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            {row.guide && !summary.remedy && <div><dt>취약 시 조치</dt><dd>{row.guide.remediation}</dd></div>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            {row.status === 'fail' && row.guide && <>{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
              <div><dt>조치 방식</dt><dd>{itemAction(row)}</dd></div>{/* ‘조치 방식’ 영역을 표시한다 */}
              <div><dt>재점검</dt><dd>{itemRecheck(row)}</dd></div>{/* ‘재점검’ 영역을 표시한다 */}
            </>}{/* 점검 보고서에서 여러 요소를 추가 태그 없이 묶는다 */}
            {row.guide && <div><dt>출처</dt><dd>{itemSource(row)}</dd></div>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
          </dl>{/* 점검 보고서 설명 목록을 닫는다 */}
        </details>{/* 점검 보고서 상세 영역을 닫는다 */}
      </div>{/* 점검 보고서 영역을 닫는다 */}
      <footer className="report-detail-footer">{/* 점검 보고서 바닥글을 배치한다 */}
        {fixAction}{/* 조치 작업을 화면에 표시한다 */}
        {row.checked_at && <time dateTime={row.checked_at}>점검 {formatDateTime(Date.parse(row.checked_at))} KST</time>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
      </footer>{/* 점검 보고서 바닥글을 닫는다 */}
      {plan && apply && ( /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
        <details className="report-command">{/* 점검 보고서 상세 영역을 배치한다 */}
          <summary>항목별 Ansible 명령</summary>{/* ‘항목별 Ansible 명령’ 펼침 제목을 표시한다 */}
          {([['plan', '변경 계획', plan], ['apply', '조치 실행', apply]] as const).map(([kind, label, command]) => ( /* 점검 보고서에서 사용할 콜백의 입력과 동작을 지정한다 */
            <div className="report-command-row" key={kind}>{/* 점검 보고서 영역을 배치한다 */}
              <div><strong>{label}</strong><button type="button" className="btn btn-text ops-button" onClick={() => void copy(command, kind)}>{/* 점검 보고서 영역을 배치한다 */}
                {copied === kind ? <ClipboardCheck size={16} aria-hidden="true" /> : <Clipboard size={16} aria-hidden="true" />}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
                {copied === kind ? '복사됨' : '복사'}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
              </button></div>{/* 점검 보고서 버튼을 닫는다 */}
              <code>{command}</code>{/* 명령을 코드 표시에 표시한다 */}
            </div> /* 점검 보고서 영역을 닫는다 */
          ))}{/* ReportDetail의 처리 범위를 닫는다 */}
          {copyFailed && <p role="status">명령을 선택해 직접 복사할 수 있습니다.</p>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
        </details> /* 점검 보고서 상세 영역을 닫는다 */
      )}{/* ReportDetail의 처리 범위를 닫는다 */}
    </Dialog> /* 점검 보고서 Dialog을 닫는다 */
  ) /* ReportDetail의 인수 구성을 마친다 */
} /* ReportDetail의 처리 범위를 닫는다 */

export function AuditReportSheet({ report, highlightWeb16, renderWeb16, renderFix, peers, failedPeers, peersPending }: { /* 점검 보고서의 AuditReportSheet을 화면에 구성한다 */
  report: ReportDocument; highlightWeb16?: boolean; renderWeb16?: (row: ReportRow) => ReactNode /* 보고서 항목에 대응하는 값을 지정한다 */
  renderFix?: (row: ReportRow) => ReactNode /* renderFix 호출에 필요한 인수를 정한다 */
  /** 같은 항목을 점검했을 수 있는 다른 노드의 최신 보고서. DBMS 항목 상세의 '다른 DB 노드 비교'에 쓴다. */
  peers?: NodeReport[] /* peers 항목에 대응하는 값을 지정한다 */
  /** 보고서를 불러오지 못한 다른 DB 노드. 비교 줄에 '불러오지 못함'으로 표시한다. */
  failedPeers?: PeerFailure[] /* failedPeers 항목에 대응하는 값을 지정한다 */
  peersPending?: boolean /* peersPending 항목에 대응하는 값을 지정한다 */
}) { /* AuditReportSheet의 처리 단계를 마친다 */
  const [sheet, setSheet] = useState<Sheet>('details') /* sheet을 화면 상태로 두고 갱신 함수를 받는다 */
  const [filter, setFilter] = useState<ReportFilter>('all') /* 필터를 화면 상태로 두고 갱신 함수를 받는다 */
  const [scope, setScope] = useState('') /* 범위를 화면 상태로 두고 갱신 함수를 받는다 */
  const [method, setMethod] = useState('') /* method를 화면 상태로 두고 갱신 함수를 받는다 */
  const [query, setQuery] = useState('') /* 조회를 화면 상태로 두고 갱신 함수를 받는다 */
  const [activeId, setActiveId] = useState<string>() /* 활성 ID를 화면 상태로 두고 갱신 함수를 받는다 */
  const [detailId, setDetailId] = useState<string>() /* 상세 정보 ID를 화면 상태로 두고 갱신 함수를 받는다 */
  const totals = counts(report.rows) /* counts 호출 결과를 totals 값으로 사용한다 */
  const scopes = [...new Set(report.rows.map(({ scope }) => scope))] /* scopes 항목의 중복을 없앤다 */
  const names = new Map(report.assets.map((asset) => [asset.id, asset.name])) /* 이름 목록 항목을 키별로 관리한다 */
  const rows = useMemo(() => { /* 조회한 행 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    const search = query.trim().toLowerCase() /* trim 호출 결과를 search 값으로 사용한다 */
    return report.rows.filter((row) => (filter === 'all' || filter === (itemAssessment(row) === 'not_applicable' ? 'not_applicable' : row.status)) && /* filter 호출 결과를 반환한다 */
      (!method || itemAssessment(row) === method) && (!scope || row.scope === scope) && /* 점검 보고서 값과 기대값을 비교한다 */
      (!search || `${itemCode(row)} ${row.title} ${itemCategory(row)}`.toLowerCase().includes(search))) /* search을 AuditReportSheet 처리에 사용한다 */
  }, [report.rows, filter, scope, method, query]) /* 점검 보고서에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  // The inspection stays on this exact finding even if a recheck changes its verdict and the filter hides it.
  const inspecting = detailId ? report.rows.find((row) => row.id === detailId) : undefined /* inspecting 조건을 만족하는 항목을 찾는다 */
  if (detailId && !inspecting) setDetailId(undefined) /* 상세 정보 ID 값이 있는지 확인한다 */
  const active = rows.find((row) => row.id === activeId) ?? (highlightWeb16 ? rows.find(isWeb16) : undefined) ?? rows.find((row) => row.status === 'fail') ?? rows[0] /* 활성 조건을 만족하는 항목을 찾는다 */
  const activeIndex = rows.findIndex((row) => row.id === active?.id) /* 활성 순번 값을 결정할 조건을 비교한다 */
  const mobile = paginate(rows, Math.floor(activeIndex / mobilePageSize), mobilePageSize) /* paginate 호출 결과를 mobile 값으로 사용한다 */
  const filtered = filter !== 'all' || Boolean(scope) || Boolean(method) || Boolean(query.trim()) /* filtered 값을 결정할 조건을 비교한다 */
  const name = report.assets.length === 1 ? report.assets[0].name : `자산 ${report.assets.length}대` /* 이름 값을 결정할 조건을 비교한다 */
  const assetReports = useMemo(() => report.assets.map((asset): NodeReport => ({ /* assetReports 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    id: asset.id, name: asset.name, role: asset.role, instanceId: asset.instanceId, /* ID 항목에 대응하는 값을 지정한다 */
    findings: report.rows.filter(({ assetId }) => assetId === asset.id), /* 항목별 판정 항목에 대응하는 값을 지정한다 */
  })), [report]) /* AuditReportSheet의 처리 단계를 마친다 */
  const activeAsset = inspecting && assetReports.find(({ id }) => id === inspecting.assetId) /* activeAsset 조건을 만족하는 항목을 찾는다 */
  const observations = inspecting && activeAsset /* 관측 목록 값을 결정할 조건을 비교한다 */
    ? observationScope(activeAsset, inspecting.code, inspecting.scope, [...assetReports, ...(peers ?? [])], failedPeers, peersPending) /* 점검 보고서 조건이 참일 때 사용할 값을 정한다 */
    : undefined /* 점검 보고서 조건이 거짓일 때 사용할 값을 정한다 */

  function inspect(row: ReportRow) { /* 행을 받아 점검 보고서의 inspect 작업을 처리한다 */
    setActiveId(row.id) /* 활성 ID를 새 상태로 갱신한다 */
    setDetailId(row.id) /* 상세 정보 ID를 새 상태로 갱신한다 */
  } /* inspect의 처리 범위를 닫는다 */

  function filterBy(value: ReportFilter) { /* 점검 보고서에서 by를 걸러낸다 */
    setFilter(value) /* 필터를 새 상태로 갱신한다 */
    setSheet('details') /* Sheet을 새 상태로 갱신한다 */
  } /* filterBy의 처리 범위를 닫는다 */

  return ( /* 점검 보고서 처리 결과를 호출부에 반환한다 */
    <section className="report-file" aria-label="취약점 상세 결과 보고서">{/* 점검 보고서 구역을 배치한다 */}
      <header className="report-cover">{/* 점검 보고서 머리글을 배치한다 */}
        <div>{/* 점검 보고서 영역을 배치한다 */}
          <div className="report-cover-label"><FileText size={16} aria-hidden="true" />취약점 상세 결과{report.demo && <span>데모</span>}</div>{/* ‘데모’ 영역을 표시한다 */}
          <h2>{name}</h2>{/* 점검 보고서 구역 제목을 배치한다 */}
          <div className="report-cover-meta">{/* 점검 보고서 영역을 배치한다 */}
            <time dateTime={new Date(report.createdAt).toISOString()}>{formatDateTime(report.createdAt)} KST</time>{/* 점검 보고서 시각을 배치한다 */}
            <span>최근 점검 범위 · {report.scope}</span>{/* 점검 보고서 문구를 배치한다 */}
            {report.assets.length === 1 && <span>{report.assets[0].platform}</span>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
          </div>{/* 점검 보고서 영역을 닫는다 */}
        </div>{/* 점검 보고서 영역을 닫는다 */}
        <div className="report-edition">{/* 점검 보고서 영역을 배치한다 */}
          <dl>{/* 점검 보고서 설명 목록을 배치한다 */}
            <div><dt>보고서</dt><dd><code title={report.id}>{report.id.slice(0, 12)}</code></dd></div>{/* ‘보고서’ 영역을 표시한다 */}
            <div><dt>점검 버전</dt><dd><code title={report.revision}>{report.revision.slice(0, 12)}</code></dd></div>{/* ‘점검 버전’ 영역을 표시한다 */}
            {report.sources?.map(({ name, revision }) => (
              <div key={name}><dt>{name}</dt><dd><code title={revision}>{revision.slice(0, 12)}</code></dd></div>
            ))}
          </dl>{/* 점검 보고서 설명 목록을 닫는다 */}
        </div>{/* 점검 보고서 영역을 닫는다 */}
      </header>{/* 점검 보고서 머리글을 닫는다 */}
      <div className={`report-counts${totals.not_applicable ? ' report-counts-with-na' : ''}`} aria-label="항목별 판정 집계">{/* 점검 보고서 영역을 배치한다 */}
        {filters.filter(({ id }) => id !== 'not_applicable' || totals.not_applicable > 0).map(({ id, label }) => ( /* 점검 보고서에서 사용할 콜백의 입력과 동작을 지정한다 */
          <button key={id} className={`report-count report-count-${id}`} type="button" aria-pressed={sheet === 'details' && filter === id} /* 점검 보고서 작업 버튼을 화면에 배치한다 */
            onClick={() => filterBy(id)}>{/* 점검 보고서에서 클릭할 때 처리할 작업을 연결한다 */}
            <span>{label}</span><strong>{id === 'all' ? totals.total : totals[id]}</strong>{/* 라벨을 문구에 표시한다 */}
          </button> /* 점검 보고서 버튼을 닫는다 */
        ))}{/* AuditReportSheet의 처리 범위를 닫는다 */}
      </div>{/* 점검 보고서 영역을 닫는다 */}
      {totals.total > 0 && <div className="report-balance" aria-hidden="true">{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
        {(['pass', 'fail', 'unknown', 'not_applicable'] as const).map((status) => <span key={status} className={`balance-${status}`} style={{ flex: totals[status] }} />)}{/* 점검 보고서에서 사용할 콜백의 입력과 동작을 지정한다 */}
      </div>}{/* 점검 보고서 영역을 닫는다 */}
      <nav className="report-sheets" aria-label="보고서 양식">{/* 점검 보고서 탐색 메뉴를 배치한다 */}
        {sheets.map(({ id, label, icon: Icon }) => ( /* sheets을 순서대로 화면에 표시한다 */
          <button type="button" key={id} aria-pressed={sheet === id} onClick={() => setSheet(id)}><Icon size={16} aria-hidden="true" />{label}</button> /* 점검 보고서 작업 버튼을 화면에 배치한다 */
        ))}{/* AuditReportSheet의 처리 범위를 닫는다 */}
      </nav>{/* 점검 보고서 탐색 메뉴를 닫는다 */}
      {sheet === 'summary' && ( /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
        <div className="report-table-scroll">{/* 점검 보고서 영역을 배치한다 */}
          <table className="report-summary-table">{/* 점검 보고서 표를 배치한다 */}
            <thead><tr>{['범위', '분류', '전체', '양호', '취약', '미확인', '해당 없음'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>{/* 점검 보고서 표 머리글을 배치한다 */}
            <tbody>{reportGroups(report.rows).map(({ scope, category, total, pass, fail, unknown, not_applicable }) => ( /* 점검 보고서 표 본문을 배치한다 */
              <tr key={`${scope}-${category}`}><td>{scope}</td><td>{category}</td><td>{total}</td><td>{pass}</td><td>{fail}</td><td>{unknown}</td><td>{not_applicable}</td></tr> /* 점검 보고서 행을 배치한다 */
            ))}</tbody>{/* tbody를 AuditReportSheet 처리에 사용한다 */}
          </table>{/* 점검 보고서 표를 닫는다 */}
        </div> /* 점검 보고서 영역을 닫는다 */
      )}{/* AuditReportSheet의 처리 범위를 닫는다 */}
      {sheet === 'assets' && ( /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
        <div className="report-table-scroll">{/* 점검 보고서 영역을 배치한다 */}
          <table className="report-assets-table">{/* 점검 보고서 표를 배치한다 */}
            <thead><tr>{['호스트명', '자산 ID', 'IP 주소', '운영체제', '발견한 서비스'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>{/* 점검 보고서 표 머리글을 배치한다 */}
            <tbody>{report.assets.map((asset) => <tr key={asset.id}>{/* 점검 보고서 표 본문을 배치한다 */}
              <th scope="row">{asset.name}</th><td><code>{asset.id}</code></td><td><code>{asset.address ?? '—'}</code></td>{/* 점검 보고서 제목 셀을 배치한다 */}
              <td>{asset.platform}</td><td>{asset.services.join(', ') || '—'}</td>{/* asset.platform을 셀에 표시한다 */}
            </tr>)}</tbody>{/* 점검 보고서 행을 닫는다 */}
          </table>{/* 점검 보고서 표를 닫는다 */}
        </div> /* 점검 보고서 영역을 닫는다 */
      )}{/* AuditReportSheet의 처리 범위를 닫는다 */}
      {sheet === 'details' && ( /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
        <div className="report-inspector">{/* 점검 보고서 영역을 배치한다 */}
          <div className="report-list">{/* 점검 보고서 영역을 배치한다 */}
            <div className="report-list-filters">{/* 점검 보고서 영역을 배치한다 */}
              <label className="report-search"><Search size={16} aria-hidden="true" /><span className="visually-hidden">점검 항목 검색</span>{/* ‘점검 항목 검색’ 입력 안내를 표시한다 */}
                <input className="form-control" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="코드 또는 항목 검색" />{/* 점검 보고서 입력란을 배치한다 */}
              </label>{/* 점검 보고서 입력 안내를 닫는다 */}
              {scopes.length > 1 && <label>{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
                <span className="visually-hidden">점검 범위 필터</span>{/* ‘점검 범위 필터’ 문구를 표시한다 */}
                <select className="form-select" value={scope} onChange={(event) => setScope(event.target.value)}>{/* 점검 보고서 선택 목록을 배치한다 */}
                  <option value="">모든 범위</option>{scopes.map((name) => <option key={name}>{name}</option>)}{/* ‘모든 범위’ 선택지를 표시한다 */}
                </select>{/* 점검 보고서 선택 목록을 닫는다 */}
              </label>}{/* 점검 보고서 입력 안내를 닫는다 */}
              <label>{/* 점검 보고서 입력 안내를 배치한다 */}
                <span className="visually-hidden">판정 방식 필터</span>{/* ‘판정 방식 필터’ 문구를 표시한다 */}
                <select className="form-select" value={method} onChange={(event) => setMethod(event.target.value)}>{/* 점검 보고서 선택 목록을 배치한다 */}
                  <option value="">모든 판정 방식</option>{/* ‘모든 판정 방식’ 선택지를 표시한다 */}
                  {Object.entries(assessmentLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}{/* 점검 보고서에서 사용할 콜백의 입력과 동작을 지정한다 */}
                </select>{/* 점검 보고서 선택 목록을 닫는다 */}
              </label>{/* 점검 보고서 입력 안내를 닫는다 */}
            </div>{/* 점검 보고서 영역을 닫는다 */}
            <div className="report-list-head"><h3>점검 항목</h3><span>{rows.length}건</span>{/* ‘점검 항목’ 영역을 표시한다 */}
              {filtered && <button className="btn btn-text ops-button" type="button" onClick={() => { setQuery(''); setScope(''); setMethod(''); setFilter('all') }}>필터 초기화</button>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
            </div>{/* 점검 보고서 영역을 닫는다 */}
            <div className="report-desktop-grid">{/* 점검 보고서 영역을 배치한다 */}
              <DataGrid rows={rows} columns={resultColumns} label="항목별 판정" height={Math.min(548, Math.max(128, rows.length * 42 + 46))} /* 점검 보고서에서 DataGrid를 렌더링한다 */
                onActivate={inspect} activeId={active?.id} />{/* onActivate를 하위 컴포넌트에 전달한다 */}
            </div>{/* 점검 보고서 영역을 닫는다 */}
            {rows.length > 0 && <div className="report-mobile-results">{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
              <RecordPager label="점검 항목" page={mobile.page} pages={mobile.pages} /* 점검 보고서에서 RecordPager을 렌더링한다 */
                onPage={(page) => setActiveId(rows[page * mobilePageSize]?.id)} />{/* onPage를 하위 컴포넌트에 전달한다 */}
              <ul className="report-mobile-list" aria-label="항목별 판정">{/* 점검 보고서 목록을 배치한다 */}
                {mobile.items.map((row) => <li key={row.id}><button type="button" aria-haspopup="dialog" data-current={row.id === active?.id} onClick={() => inspect(row)}>{/* mobile.items을 순서대로 화면에 표시한다 */}
                  <span><code>{itemCode(row)}</code><strong>{row.title}</strong></span><VerdictBadge row={row} /><ChevronRight size={16} aria-hidden="true" />{/* 점검 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                </button></li>)}{/* 점검 보고서 버튼을 닫는다 */}
              </ul>{/* 점검 보고서 목록을 닫는다 */}
            </div>}{/* 점검 보고서 영역을 닫는다 */}
          </div>{/* 점검 보고서 영역을 닫는다 */}
          {inspecting && <ReportDetail key={inspecting.id} row={inspecting} assetName={names.get(inspecting.assetId)} /* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */
            onClose={() => setDetailId(undefined)} observations={observations} /* onClose를 하위 컴포넌트에 전달한다 */
            fixAction={renderWeb16 && isWeb16(inspecting) && inspecting.status === 'fail' ? renderWeb16(inspecting) : renderFix?.(inspecting)} />}{/* 조치 작업을 하위 컴포넌트에 전달한다 */}
          {!rows.length && <p className="report-empty" role="status">조건에 맞는 점검 항목이 없습니다.</p>}{/* 표시 조건에 맞는 점검 보고서 내용만 렌더링한다 */}
        </div> /* 점검 보고서 영역을 닫는다 */
      )}{/* AuditReportSheet의 처리 범위를 닫는다 */}
    </section> /* 점검 보고서 구역을 닫는다 */
  ) /* AuditReportSheet의 인수 구성을 마친다 */
} /* AuditReportSheet의 처리 범위를 닫는다 */
