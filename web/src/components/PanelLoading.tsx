import './panelLoading.css' /* 로딩 표시 화면에 panelLoading.css 스타일을 적용한다 */

export function LoadingRows({ label, count = 3 }: { label: string; count?: number }) { /* 로딩 표시의 LoadingRows을 화면에 구성한다 */
  return <div className="panel-loading-rows" role="status">{/* 로딩 표시 영역을 배치한다 */}
    <span className="visually-hidden">{label}</span>{/* 라벨을 문구에 표시한다 */}
    {Array.from({ length: count }, (_, index) => <span className="panel-loading-row" aria-hidden="true" key={index}>{/* 로딩 표시에서 사용할 콜백의 입력과 동작을 지정한다 */}
      <i /><i />{/* 로딩 표시 i를 배치한다 */}
    </span>)}{/* 로딩 표시 문구를 닫는다 */}
  </div> /* 로딩 표시 영역을 닫는다 */
} /* LoadingRows의 처리 범위를 닫는다 */

export function LoadingPanel({ label, count = 5 }: { label: string; count?: number }) { /* 로딩 표시의 LoadingPanel을 화면에 구성한다 */
  return <section className="card panel panel-body" aria-busy="true" aria-label={label}>{/* 로딩 표시 구역을 배치한다 */}
    <LoadingRows label={label} count={count} />{/* 로딩 표시에서 LoadingRows을 렌더링한다 */}
  </section> /* 로딩 표시 구역을 닫는다 */
} /* LoadingPanel의 처리 범위를 닫는다 */
