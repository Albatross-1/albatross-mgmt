import './panelLoading.css'

export function LoadingRows({ label, count = 3 }: { label: string; count?: number }) {
  return <div className="panel-loading-rows" role="status">
    <span className="visually-hidden">{label}</span>
    {Array.from({ length: count }, (_, index) => <span className="panel-loading-row" aria-hidden="true" key={index}>
      <i /><i />
    </span>)}
  </div>
}

export function LoadingPanel({ label, count = 5 }: { label: string; count?: number }) {
  return <section className="card panel panel-body" aria-busy="true" aria-label={label}>
    <LoadingRows label={label} count={count} />
  </section>
}
