import { Activity, ArrowRight, ArrowUpRight, ChevronRight, CircleMinus, Cloud, TriangleAlert } from 'lucide-react' /* 홈 화면에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* 홈 화면에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { AwsPricingPanel } from './AwsPricingPanel' /* 홈 화면에 필요한 AwsPricingPanel 모듈을 불러온다 */
import { fetchPublicHealth, healthServices } from './awsPublicData' /* 홈 화면에 필요한 awsPublicData 모듈을 불러온다 */
import type { HealthService, PublicHealthEvent } from './awsPublicData' /* awsPublicData에서 타입 정보만 가져온다 */
import { HomeAwsOverview, HomeLoading } from './HomeAwsSummary' /* 홈 화면에 필요한 HomeAwsSummary 모듈을 불러온다 */
import { ManagementHostMetrics } from './ManagementHostMetrics' /* 홈 화면에 필요한 ManagementHostMetrics 모듈을 불러온다 */
import silkPoster from '../../login-preview/blue-silk.webp' /* 홈 화면에 필요한 blue-silk.webp 모듈을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 홈 화면에 필요한 PanelLoading 모듈을 불러온다 */
import { formatDateTime } from '../../utils/time' /* 홈 화면에 필요한 time 모듈을 불러온다 */
import '../../managementHome.css' /* 홈 화면 화면에 managementHome.css 스타일을 적용한다 */

function usePublicHealth() { /* 홈 화면에서 공개 상태 검사를 관리한다 */
  const [health, setHealth] = useState<Partial<Record<HealthService, PublicHealthEvent[] | null>>>({}) /* 상태 검사를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* 홈 화면 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* 홈 화면 요청을 취소할 제어 객체를 만든다 */
    const { signal } = controller /* 홈 화면의 신호를 정한다 */
    for (const { id } of healthServices) { /* 홈 화면에서 { id }를 하나씩 처리한다 */
      const update = (result: PublicHealthEvent[] | null) => { /* 홈 화면에서 사용할 갱신 함수를 정의한다 */
        if (!signal.aborted) setHealth((previous) => ({ ...previous, [id]: result })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* update의 처리 범위를 닫는다 */
      void fetchPublicHealth(id, signal).then(update, () => update(null)) /* 홈 화면 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    } /* usePublicHealth의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 홈 화면 요청을 중단한다 */
  }, []) /* 홈 화면에서 같은 작업을 매번 다시 만들지 않는다 */

  return health /* 상태 검사를 호출부에 반환한다 */
} /* usePublicHealth의 처리 범위를 닫는다 */

export function ManagementHome({ stacks, directoryLoading, directoryError, onSelectStack, awsNotice, awsAvailable, awsChecking, awsVersion }: { /* 홈 화면의 ManagementHome를 화면에 구성한다 */
  stacks: ManagedStack[]; directoryLoading: boolean; directoryError?: string; onSelectStack: (id: string) => void /* 스택 목록 항목에 대응하는 값을 지정한다 */
  awsNotice: ReactNode; awsAvailable: boolean; awsChecking: boolean; awsVersion: number /* AWS 안내 항목에 대응하는 값을 지정한다 */
}) { /* ManagementHome의 처리 단계를 마친다 */
  const health = usePublicHealth() /* 홈 화면에서 상태 검사를 관리할 훅을 호출한다 */

  return <div id="home" className="page management-home">{/* 홈 화면 영역을 배치한다 */}
    <section className="home-lead" aria-labelledby="home-title">{/* 홈 화면 구역을 배치한다 */}
      <img src={silkPoster} alt="" className="home-silk" width="940" height="600" />{/* 홈 화면 img을 배치한다 */}
      <div className="home-intro">{/* 홈 화면 영역을 배치한다 */}
        <h1 id="home-title" tabIndex={-1}>Albatross 홈</h1>{/* 홈 화면 화면 제목을 배치한다 */}
        <p>내 AWS 리소스와 이번 달 무료 한도, 서울 리전 요금표를 확인하세요.</p>{/* 홈 화면 문단을 배치한다 */}
        <div className="home-intro-actions">{/* 홈 화면 영역을 배치한다 */}
          <a className="btn btn-solid ops-button home-primary" href="#overview">운영 현황 열기 <ArrowRight size={16} aria-hidden="true" /></a>{/* ‘운영 현황 열기’ 링크를 표시한다 */}
          <a className="btn btn-outline ops-button" href="#home-prices">AWS 요금 보기</a>{/* 홈 화면 링크를 배치한다 */}
        </div>{/* 홈 화면 영역을 닫는다 */}
      </div>{/* 홈 화면 영역을 닫는다 */}
      <section className="home-environments" aria-labelledby="home-environments">{/* 홈 화면 구역을 배치한다 */}
        <h2 id="home-environments">관리 환경</h2>{/* ‘관리 환경’ 구역 제목을 표시한다 */}
        <div className="home-environment-body">{/* 홈 화면 영역을 배치한다 */}
        {directoryLoading && !stacks.length ? <LoadingRows label="관리 환경 조회 중" count={2} /> /* 표시 조건에 맞는 홈 화면 내용만 렌더링한다 */
          : directoryError && !stacks.length ? <p className="subtle">관리 환경을 불러오지 못했습니다.</p> /* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */
            : !stacks.length ? <p className="subtle">등록된 환경이 없습니다.</p> /* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */
              : <ul>{stacks.map(({ stack_id, display_name, project, region }) => <li key={stack_id}>{/* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */}
                <a href={`?stack_id=${encodeURIComponent(stack_id)}#overview`} onClick={(event) => { /* 홈 화면 링크를 배치한다 */
                  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return /* event.altKey 조건에 따라 홈 화면 처리를 나눈다 */
                  event.preventDefault() /* 홈 화면에서 preventDefault을 호출한다 */
                  onSelectStack(stack_id) /* 홈 화면에서 onSelectStack을 호출한다 */
                }}>{/* ManagementHome의 처리 범위를 닫는다 */}
                  <span className="home-resource-icon"><Cloud size={18} aria-hidden="true" /></span>{/* 홈 화면의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                  <span><strong>{display_name}</strong><small><span>{project}</span><code>{region}</code></small></span>{/* 표시 이름을 문구에 표시한다 */}
                  <ChevronRight size={16} aria-hidden="true" />{/* 홈 화면의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                </a>{/* 홈 화면 링크를 닫는다 */}
              </li>)}</ul>}{/* 홈 화면 목록 항목을 닫는다 */}
        </div>{/* 홈 화면 영역을 닫는다 */}
      </section>{/* 홈 화면 구역을 닫는다 */}
    </section>{/* 홈 화면 구역을 닫는다 */}

    <ManagementHostMetrics />{/* 홈 화면에서 ManagementHostMetrics을 렌더링한다 */}
    {awsNotice}{/* AWS 안내를 화면에 표시한다 */}
    <HomeAwsOverview key={`${awsVersion}:${awsAvailable}`} enabled={awsAvailable} checking={awsChecking} />{/* 홈 화면에서 HomeAwsOverview를 렌더링한다 */}

    <div className="home-public">{/* 홈 화면 영역을 배치한다 */}
      <AwsPricingPanel />{/* 홈 화면에서 AwsPricingPanel을 렌더링한다 */}
      <section className="card panel home-public-card" aria-labelledby="home-health">{/* 홈 화면 구역을 배치한다 */}
        <header className="home-public-heading">{/* 홈 화면 머리글을 배치한다 */}
          <div>{/* 홈 화면 영역을 배치한다 */}
            <h2 id="home-health"><Activity size={19} aria-hidden="true" /> AWS 공개 공지</h2>{/* 홈 화면의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            <p>서울 리전 · AWS 서비스 상태</p>{/* ‘서울 리전 · AWS 서비스 상태’ 문단을 표시한다 */}
          </div>{/* 홈 화면 영역을 닫는다 */}
          <a href="https://health.aws.amazon.com/health/status" target="_blank" rel="noreferrer">AWS Health <ArrowUpRight size={14} aria-hidden="true" /></a>{/* 홈 화면의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </header>{/* 홈 화면 머리글을 닫는다 */}
        <ul className="home-feed home-feed-notices">{/* 홈 화면 목록을 배치한다 */}
          {healthServices.map(({ id, name }) => { /* 상태 검사 서비스 목록을 순서대로 화면에 표시한다 */
            const result = health[id] /* 지정한 위치에서 결과를 읽는다 */
            const event = result?.[0] /* 홈 화면의 이벤트를 정한다 */
            return <li key={id}>{/* 홈 화면 목록 항목을 배치한다 */}
              <div className="home-feed-row">{/* 홈 화면 영역을 배치한다 */}
                <strong>{name}</strong>{/* 이름을 강조 문구에 표시한다 */}
                {result === undefined ? <HomeLoading label={`${name} 공개 공지 조회 중`} /> /* 표시 조건에 맞는 홈 화면 내용만 렌더링한다 */
                  : result === null ? <span className="home-health-icon" title="공개 공지를 불러오지 못했습니다">{/* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */}
                    <TriangleAlert size={17} aria-hidden="true" /><span className="visually-hidden">조회 실패</span></span> /* ‘조회 실패’ TriangleAlert을 표시한다 */
                    : event ? <time dateTime={event.at}>{formatDateTime(Date.parse(event.at))}</time> /* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */
                      : <span className="home-health-icon" title="최근 공개 공지 없음"><CircleMinus size={17} aria-hidden="true" />{/* 홈 화면 조건이 거짓일 때 사용할 값을 정한다 */}
                        <span className="visually-hidden">최근 공개 공지 없음</span></span>}{/* ‘최근 공개 공지 없음’ 문구를 표시한다 */}
              </div>{/* 홈 화면 영역을 닫는다 */}
              {event && <p>{event.title}</p>}{/* 표시 조건에 맞는 홈 화면 내용만 렌더링한다 */}
            </li> /* 홈 화면 목록 항목을 닫는다 */
          })}{/* ManagementHome의 처리 범위를 닫는다 */}
        </ul>{/* 홈 화면 목록을 닫는다 */}
        <p className="home-public-note">AWS가 공개한 서비스 공지입니다. 계정별 이벤트는 AWS Health에서 확인하세요.</p>{/* 홈 화면 문단을 배치한다 */}
      </section>{/* 홈 화면 구역을 닫는다 */}

    </div>{/* 홈 화면 영역을 닫는다 */}
  </div> /* 홈 화면 영역을 닫는다 */
} /* ManagementHome의 처리 범위를 닫는다 */
