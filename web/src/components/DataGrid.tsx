import { CellStyleModule, ClientSideRowModelModule, LocaleModule, RowStyleModule, themeQuartz } from 'ag-grid-community' /* 데이터 표에 필요한 ag-grid-community 모듈을 불러온다 */
import type { ColDef, GetRowIdParams } from 'ag-grid-community' /* ag-grid-community에서 타입 정보만 가져온다 */
import { AgGridReact } from 'ag-grid-react' /* 데이터 표에 필요한 ag-grid-react 모듈을 불러온다 */

const modules = [ClientSideRowModelModule, CellStyleModule, LocaleModule, RowStyleModule] /* 데이터 표의 modules을 정한다 */
const defaultColDef: ColDef = { sortable: true, resizable: true, suppressMovable: true } /* 데이터 표의 defaultColDef을 정한다 */
const localeText = { noRowsToShow: '표시할 데이터 없음', ariaSortableColumn: 'Enter 키로 정렬' } /* 데이터 표의 localeText을 정한다 */

const theme = themeQuartz.withParams({ /* withParams 호출 결과를 테마 값으로 사용한다 */
  accentColor: 'var(--blue)', /* accentColor 항목에 대응하는 값을 지정한다 */
  backgroundColor: 'var(--paper)', /* backgroundColor 항목에 대응하는 값을 지정한다 */
  foregroundColor: 'var(--ink)', /* foregroundColor 항목에 대응하는 값을 지정한다 */
  borderColor: 'var(--line)', /* borderColor 항목에 대응하는 값을 지정한다 */
  headerBackgroundColor: 'var(--surface-soft)', /* headerBackgroundColor 항목에 대응하는 값을 지정한다 */
  headerTextColor: 'var(--muted)', /* 헤더 문자열 색상 항목에 대응하는 값을 지정한다 */
  rowHoverColor: 'var(--blue-bg)', /* rowHoverColor 항목에 대응하는 값을 지정한다 */
  fontFamily: 'var(--ui-font)', /* fontFamily 항목에 대응하는 값을 지정한다 */
  fontSize: 13, /* fontSize 항목에 대응하는 값을 지정한다 */
  spacing: 8, /* spacing 항목에 대응하는 값을 지정한다 */
  headerHeight: 44, /* 헤더 높이 항목에 대응하는 값을 지정한다 */
  rowHeight: 42, /* 행 높이 항목에 대응하는 값을 지정한다 */
  wrapperBorderRadius: 8, /* wrapperBorderRadius 항목에 대응하는 값을 지정한다 */
}) /* 데이터 표의 처리 범위를 닫는다 */

function rowId<Row extends { id: string }>({ data }: GetRowIdParams<Row>) { /* 데이터 표에서 rowId 작업을 처리한다 */
  return data.id /* data.id를 호출부에 반환한다 */
} /* rowId의 처리 범위를 닫는다 */

export function DataGrid<Row extends { id: string }>({ rows, columns, label, height, onActivate, activeId }: { /* 데이터 표의 DataGrid를 화면에 구성한다 */
  rows: Row[] /* 조회한 행 항목에 대응하는 값을 지정한다 */
  columns: ColDef<Row>[] /* 열 목록 항목에 대응하는 값을 지정한다 */
  label: string /* 라벨 항목에 대응하는 값을 지정한다 */
  height?: number /* 높이 항목에 대응하는 값을 지정한다 */
  onActivate?: (row: Row) => void /* onActivate 호출에 필요한 인수를 정한다 */
  activeId?: string /* 활성 ID 항목에 대응하는 값을 지정한다 */
}) { /* DataGrid의 처리 단계를 마친다 */
  return ( /* 데이터 표 처리 결과를 호출부에 반환한다 */
    <section aria-label={label} className="data-grid" style={{ height }}>{/* 데이터 표 구역을 배치한다 */}
      <AgGridReact<Row> /* 데이터 표에서 AgGridReact을 렌더링한다 */
        modules={modules} /* modules을 하위 컴포넌트에 전달한다 */
        theme={theme} /* 테마를 하위 컴포넌트에 전달한다 */
        rowData={rows} /* 행 데이터를 하위 컴포넌트에 전달한다 */
        columnDefs={columns} /* columnDefs을 하위 컴포넌트에 전달한다 */
        defaultColDef={defaultColDef} /* defaultColDef을 하위 컴포넌트에 전달한다 */
        localeText={localeText} /* localeText을 하위 컴포넌트에 전달한다 */
        getRowId={rowId} /* getRowId를 하위 컴포넌트에 전달한다 */
        onRowClicked={onActivate && (({ data }) => { if (data) onActivate(data) })} /* onRowClicked를 하위 컴포넌트에 전달한다 */
        onCellKeyDown={onActivate && (({ data, event }) => { /* onCellKeyDown을 하위 컴포넌트에 전달한다 */
          if (data && event instanceof KeyboardEvent && event.key === 'Enter') onActivate(data) /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
        })} /* DataGrid의 처리 범위를 닫는다 */
        rowClassRules={activeId ? { 'report-grid-active': ({ data }) => data?.id === activeId } : undefined} /* rowClassRules을 하위 컴포넌트에 전달한다 */
        domLayout={height ? 'normal' : 'autoHeight'} /* domLayout을 하위 컴포넌트에 전달한다 */
        ensureDomOrder /* ensureDomOrder을 DataGrid 처리에 사용한다 */
        animateRows={false} /* animateRows을 하위 컴포넌트에 전달한다 */
      />{/* DataGrid의 인수 구성을 마친다 */}
    </section> /* 데이터 표 구역을 닫는다 */
  ) /* DataGrid의 인수 구성을 마친다 */
} /* DataGrid의 처리 범위를 닫는다 */
