import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type Sample = { label: string; value: number }

type TrendChartProps = {
  samples: Sample[]
  title: string
  series: string
  formatValue: (value: number) => string
  domain?: [number, number]
  showAxes?: boolean
}

export function TrendChart({ samples, title, series, formatValue, domain = [0, 100], showAxes = false }: TrendChartProps) {
  const axis = { fill: 'var(--muted)', fontFamily: 'var(--mono)', fontSize: 11 }
  const margin = showAxes ? { top: 8, right: 16, left: 0, bottom: 2 } : { top: 6, right: 4, left: 4, bottom: 4 }

  return (
    <div className={`trend-chart${showAxes ? ' with-axes' : ''}`}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={samples} margin={margin} accessibilityLayer title={title}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis dataKey="label" hide={!showAxes} tick={axis} tickLine={false} axisLine={false} minTickGap={9} />
          <YAxis domain={domain} hide={!showAxes} tick={axis} tickLine={false} axisLine={false} tickFormatter={formatValue} tickCount={3} width={56} />
          <Tooltip
            formatter={(value) => typeof value === 'number' ? [formatValue(value), series] : [value, series]}
            cursor={{ stroke: 'var(--route)', strokeDasharray: '3 3' }}
            contentStyle={{ background: 'var(--paper)', border: '1px solid var(--line)', borderRadius: 8 }}
            itemStyle={{ color: 'var(--ink)' }}
            labelStyle={{ color: 'var(--muted)' }}
            isAnimationActive={false}
          />
          <Area
            dataKey="value"
            type="linear"
            baseValue={domain[0]}
            stroke="var(--blue)"
            strokeWidth={2}
            fill="var(--blue-bg)"
            fillOpacity={1}
            activeDot={{ r: 4, fill: 'var(--blue)', stroke: 'var(--paper)', strokeWidth: 2 }}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}
