import { CellStyleModule, ClientSideRowModelModule, LocaleModule, RowStyleModule, themeQuartz } from 'ag-grid-community'
import type { ColDef, GetRowIdParams } from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'

const modules = [ClientSideRowModelModule, CellStyleModule, LocaleModule, RowStyleModule]
const defaultColDef: ColDef = { sortable: true, resizable: true, suppressMovable: true }
const localeText = { noRowsToShow: '표시할 데이터 없음', ariaSortableColumn: 'Enter 키로 정렬' }

const theme = themeQuartz.withParams({
  accentColor: 'var(--blue)',
  backgroundColor: 'var(--paper)',
  foregroundColor: 'var(--ink)',
  borderColor: 'var(--line)',
  headerBackgroundColor: 'var(--surface-soft)',
  headerTextColor: 'var(--muted)',
  rowHoverColor: 'var(--blue-bg)',
  fontFamily: 'var(--ui-font)',
  fontSize: 13,
  spacing: 8,
  headerHeight: 44,
  rowHeight: 42,
  wrapperBorderRadius: 8,
})

function rowId<Row extends { id: string }>({ data }: GetRowIdParams<Row>) {
  return data.id
}

export function DataGrid<Row extends { id: string }>({ rows, columns, label, height, onActivate, activeId }: {
  rows: Row[]
  columns: ColDef<Row>[]
  label: string
  height?: number
  onActivate?: (row: Row) => void
  activeId?: string
}) {
  return (
    <section aria-label={label} className="data-grid" style={{ height }}>
      <AgGridReact<Row>
        modules={modules}
        theme={theme}
        rowData={rows}
        columnDefs={columns}
        defaultColDef={defaultColDef}
        localeText={localeText}
        getRowId={rowId}
        onRowClicked={onActivate && (({ data }) => { if (data) onActivate(data) })}
        onCellKeyDown={onActivate && (({ data, event }) => {
          if (data && event instanceof KeyboardEvent && event.key === 'Enter') onActivate(data)
        })}
        rowClassRules={activeId ? { 'report-grid-active': ({ data }) => data?.id === activeId } : undefined}
        domLayout={height ? 'normal' : 'autoHeight'}
        ensureDomOrder
        animateRows={false}
      />
    </section>
  )
}
