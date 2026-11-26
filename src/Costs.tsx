import { ChevronDown } from 'lucide-react'
import type { ColDef } from 'ag-grid-community'
import { DataGrid } from './DataGrid'
import { TrendChart } from './TrendChart'
import type { DemoEnvironment } from './demo'

const add = (total: number, amount: number) => total + amount
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const usd = (cents: number) => currency.format(cents / 100)
const formatCostDate = new Intl.DateTimeFormat('ko-KR', { month: 'long', day: 'numeric', timeZone: 'UTC' }).format

type ServiceCost = { id: string; cost: number; share: number }
const serviceColumns: ColDef<ServiceCost>[] = [
  { field: 'id', headerName: '서비스', flex: 1, minWidth: 132 },
  {
    field: 'cost', headerName: '비용', width: 90, minWidth: 82,
    headerClass: 'numeric-header', cellClass: 'numeric-cell mono',
    valueFormatter: ({ value }) => typeof value === 'number' ? usd(value) : '—',
  },
  {
    field: 'share', headerName: '비중', width: 84, minWidth: 72,
    headerClass: 'numeric-header', cellClass: 'numeric-cell mono',
    valueFormatter: ({ value }) => typeof value === 'number' ? `${value.toFixed(1)}%` : '—',
  },
]

export function Costs({ costData }: { costData: DemoEnvironment['costs'] }) {
  const days = costData.days
  const totals = costData.services.map((_, index) => days.map(({ cents }) => cents[index] ?? 0).reduce(add, 0))
  const monthly = totals.reduce(add, 0)
  const latestWeek = days.slice(-7).map(({ date, cents }) => ({ date, cost: cents.reduce(add, 0) }))
  const samples = latestWeek.map(({ date, cost }) => ({ label: `${Number(date.slice(-2))}일`, value: cost }))
  const plotMin = Math.floor(Math.min(...samples.map((sample) => sample.value)) / 50) * 50
  const plotMax = Math.max(plotMin + 50, Math.ceil(Math.max(...samples.map((sample) => sample.value)) / 50) * 50)
  const serviceRows: ServiceCost[] = costData.services.map((id, index) => ({ id, cost: totals[index], share: monthly ? totals[index] / monthly * 100 : 0 }))
  const first = days[0]
  const last = latestWeek.at(-1)

  return (
    <div className="page">
      <header className="page-heading">
        <h1 tabIndex={-1}>AWS 비용</h1>
        <span className="subtle mono">Project={costData.project}</span>
      </header>
      <div className="summary-strip row g-0">
        <section className="stat col"><h2>월 누계</h2><div className="stat-value mono">{usd(monthly)}</div>{first && last && <p>{formatCostDate(Date.parse(first.date))}–{formatCostDate(Date.parse(last.date))} · UTC</p>}</section>
        <section className="stat col"><h2>최근 집계일</h2><div className="stat-value mono">{last ? usd(last.cost) : '—'}</div>{last && <p>{formatCostDate(Date.parse(last.date))} · UTC</p>}</section>
      </div>
      <div className="row g-3">
        <div className="col-12 xl:col-8">
          <section className="card panel" aria-labelledby="daily-cost">
            <header className="panel-heading"><h2 id="daily-cost">최근 7일 비용</h2><span className="subtle mono">USD · UTC</span></header>
            <div className="cost-chart">
              {samples.length > 0 ? <TrendChart samples={samples} title="최근 7일 AWS 비용 추이" series="일별 비용" formatValue={usd} domain={[plotMin, plotMax]} showAxes /> : <p className="subtle">비용 데이터 없음</p>}
            </div>
            <details className="detail-disclosure cost-values">
              <summary>일별 내역 <ChevronDown size={16} aria-hidden="true" /></summary>
              <dl>{latestWeek.map(({ date, cost }) => <div key={date}><dt>{formatCostDate(Date.parse(date))}</dt><dd className="mono">{usd(cost)}</dd></div>)}</dl>
            </details>
          </section>
        </div>
        <div className="col-12 xl:col-4">
          <section className="card panel" aria-labelledby="service-cost">
            <header className="panel-heading"><h2 id="service-cost">서비스별 비용</h2><span className="subtle">월 누계</span></header>
            <div className="cost-table"><DataGrid rows={serviceRows} columns={serviceColumns} label="서비스별 AWS 비용" /></div>
          </section>
        </div>
      </div>
    </div>
  )
}
