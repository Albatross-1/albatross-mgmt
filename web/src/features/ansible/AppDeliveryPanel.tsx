import { useEffect, useId, useRef, useState } from 'react' /* 자동 배포 설정에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { ChevronDown, Clock3, LoaderCircle } from 'lucide-react' /* 자동 배포 설정에 쓸 아이콘을 선택한다 */
import { ApiError, jsonPost, requestJson } from '../../api/client.ts' /* 자동 배포 설정에 필요한 client.ts 모듈을 불러온다 */
import { ConfirmDialog } from '../../components/Dialog' /* 자동 배포 설정에 필요한 Dialog 모듈을 불러온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 자동 배포 설정에 필요한 PanelLoading 모듈을 불러온다 */
import { StatusMark, WorkloadMark } from '../../components/visuals' /* 자동 배포 설정에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { useOperationToasts } from '../../shared/operationToasts' /* 자동 배포 설정에 필요한 operationToasts 모듈을 불러온다 */
import { formatDateTime, formatTime } from '../../utils/time' /* 자동 배포 설정에 필요한 time 모듈을 불러온다 */
import { changes, labels, latestDeliveryJobs, names, progress, summary } from './appDelivery' /* 자동 배포 설정에 필요한 appDelivery 모듈을 불러온다 */
import type { Delivery, Job, Policy, Role } from './appDelivery' /* appDelivery에서 타입 정보만 가져온다 */
import './appDelivery.css' /* 자동 배포 설정 화면에 appDelivery.css 스타일을 적용한다 */

type Choice = { policy: Policy; operation: 'enable' | 'disable' | 'retry' | 'rollback' } /* 자동 배포 설정에서 사용할 Choice 타입을 정의한다 */

function Commit({ role, value }: { role: Role; value: string }) { /* 자동 배포 설정의 Commit을 화면에 구성한다 */
  const repo = role === 'web' ? 'example-fe' : 'example-be' /* 저장소 값을 결정할 조건을 비교한다 */
  return <a href={'https://github.com/Albatross-1/' + repo + '/commit/' + value} /* 자동 배포 설정 링크를 배치한다 */
    target="_blank" rel="noopener noreferrer" aria-label={repo + ' 커밋 ' + value.slice(0, 7)}>{/* 자동 배포 설정의 대상을 정한다 */}
    <code>{value.slice(0, 7)}</code></a> /* 자동 배포 설정 코드 표시를 배치한다 */
} /* Commit의 처리 범위를 닫는다 */

export function AppDeliveryPanel({ view, stackId, busy, subtitle, onChange }: { /* 자동 배포 설정의 AppDeliveryPanel을 화면에 구성한다 */
  view: Delivery; stackId: string; busy: boolean; subtitle?: string; onChange: (view: Delivery) => void /* 화면 항목에 대응하는 값을 지정한다 */
}) { /* AppDeliveryPanel의 처리 단계를 마친다 */
  const notify = useOperationToasts() /* 자동 배포 설정에서 notify를 관리할 훅을 호출한다 */
  const previous = useRef(view.history) /* 렌더링 사이에 이전을 보관할 참조를 만든다 */
  const request = useRef<AbortController | null>(null) /* 렌더링 사이에 요청을 보관할 참조를 만든다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const titleId = useId() /* 자동 배포 설정에서 제목 ID를 관리할 훅을 호출한다 */
  const [choice, setChoice] = useState<Choice>() /* choice를 화면 상태로 두고 갱신 함수를 받는다 */
  const [saving, setSaving] = useState(false) /* saving을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState('') /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const locked = busy || saving || view.history.some(progress) /* locked 조건을 만족하는 항목을 찾는다 */
  const rollback = choice?.operation === 'rollback' /* rollback 값을 결정할 조건을 비교한다 */
  const retry = choice?.operation === 'retry' /* retry 값을 결정할 조건을 비교한다 */
  useEffect(() => () => request.current?.abort(), []) /* 자동 배포 설정 상태와 외부 동작을 동기화한다 */
  useEffect(() => { /* 자동 배포 설정 상태와 외부 동작을 동기화한다 */
    for (const job of changes(previous.current, view.history)) { /* 자동 배포 설정에서 작업을 하나씩 처리한다 */
      notify({ id: 'delivery-' + job.id, title: names[job.role] + ' ' + labels[job.status], /* 자동 배포 설정에서 notify를 호출한다 */
        subtitle, status: progress(job) ? 'pending' : job.status === 'succeeded' ? 'success' : 'error' }) /* subtitle를 관련 항목에 포함한다 */
    } /* AppDeliveryPanel의 처리 범위를 닫는다 */
    previous.current = view.history /* 자동 배포 설정의 previous.current을 정한다 */
  }, [notify, subtitle, view.history]) /* 자동 배포 설정에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  async function save({ policy, operation }: Choice) { /* operation을 받아 자동 배포 설정의 save 작업을 처리한다 */
    if (request.current || locked) return /* request.current 조건에 따라 자동 배포 설정 처리를 나눈다 */
    const controller = new AbortController() /* 자동 배포 설정 요청을 취소할 제어 객체를 만든다 */
    request.current = controller /* 자동 배포 설정의 request.current을 정한다 */
    setSaving(true) /* Saving을 새 상태로 갱신한다 */
    setError('') /* 오류를 새 상태로 갱신한다 */
    dialog.current?.close() /* 대화상자를 save 처리에 사용한다 */
    try { /* 자동 배포 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const response = await requestJson<Delivery>('/api/stacks/' + encodeURIComponent(stackId) + '/ansible/releases', /* 비동기 작업을 마친 뒤 응답을 받는다 */
        '배포 설정을 저장하지 못했습니다.', { signal: controller.signal, /* ‘배포 설정을 저장하지 못했습니다’ 문구를 자동 배포 설정에 포함한다 */
          ...jsonPost({ role: policy.role, version: policy.version, operation: operation === 'retry' ? 'enable' : operation, vpc_id: view.vpc_id }, /* 자동 배포 설정에서 jsonPost을 호출한다 */
            undefined, { 'X-Albatross-Ansible': '1' }) }) /* undefined를 관련 항목에 포함한다 */
      if (response.vpc_id !== view.vpc_id) throw new Error() /* 자동 배포 설정의 VPC 식별자 조건을 검사한다 */
      if (!controller.signal.aborted) onChange(response) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } catch (err) { /* 자동 배포 설정에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : '배포 설정을 다시 확인하세요.') /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } finally { /* 자동 배포 설정 성공 여부와 관계없이 마무리한다 */
      request.current = null /* request.current 값이 아직 없음을 나타낸다 */
      if (!controller.signal.aborted) setSaving(false) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* save의 처리 범위를 닫는다 */
  } /* save의 처리 범위를 닫는다 */

  function confirm(policy: Policy, operation: Choice['operation']) { /* 정책, operation을 받아 자동 배포 설정의 confirm 작업을 처리한다 */
    setChoice({ policy, operation }) /* Choice를 새 상태로 갱신한다 */
    dialog.current?.showModal() /* 대화상자를 confirm 처리에 사용한다 */
  } /* confirm의 처리 범위를 닫는다 */

  const history = latestDeliveryJobs(view.history) /* latestDeliveryJobs 호출 결과를 이력 값으로 사용한다 */
  return <DeliveryCard>{/* 자동 배포 설정에서 DeliveryCard를 렌더링한다 */}
    <div className="app-delivery-apps">{/* 자동 배포 설정 영역을 배치한다 */}
      {view.apps.map(app => { /* view.apps을 순서대로 화면에 표시한다 */
        const state = summary(app, history) /* summary 호출 결과를 상태 값으로 사용한다 */
        const latestJob = history.find((job) => job.role === app.role) /* 최근 작업 조건을 만족하는 항목을 찾는다 */
        const showState = Boolean(app.reason || latestJob && progress(latestJob)) /* showState 값을 결정할 조건을 비교한다 */
        return <section className="app-delivery-app" key={app.role} aria-label={`${names[app.role]} 배포 설정`}>{/* 자동 배포 설정 구역을 배치한다 */}
          <header>{/* 자동 배포 설정 머리글을 배치한다 */}
            <h4><WorkloadMark names={[app.role === 'web' ? 'NGINX' : 'FastAPI']} />{names[app.role]}</h4>{/* 자동 배포 설정 세부 제목을 배치한다 */}
            <button type="button" className="app-follow" role="switch" aria-checked={app.enabled} /* 자동 배포 설정 작업 버튼을 화면에 배치한다 */
              aria-label={`${names[app.role]} 자동 배포`} disabled={locked} /* 자동 배포 설정에서 보조 기기가 읽을 이름을 지정한다 */
              onClick={() => app.enabled ? void save({ policy: app, operation: 'disable' }) : confirm(app, 'enable')}>{/* 자동 배포 설정에서 클릭할 때 처리할 작업을 연결한다 */}
              자동 배포<span aria-hidden="true" />{/* ‘자동 배포’ 문구를 자동 배포 설정에 포함한다 */}
            </button>{/* 자동 배포 설정 버튼을 닫는다 */}
          </header>{/* 자동 배포 설정 머리글을 닫는다 */}
          <div className="app-delivery-versions">{/* 자동 배포 설정 영역을 배치한다 */}
            <span>최근 적용 {app.current ? <Commit role={app.role} value={app.current} /> : '—'}</span>{/* 자동 배포 설정 문구를 배치한다 */}
            {app.latest && app.latest !== app.current && <span>최신 빌드 <Commit role={app.role} value={app.latest} /></span>}{/* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */}
          </div>{/* 자동 배포 설정 영역을 닫는다 */}
          {showState && <p className="subtle" role="status">{state}</p>}{/* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */}
          <div className="app-delivery-actions">{/* 자동 배포 설정 영역을 배치한다 */}
            {app.enabled && app.reason && !['release_waiting', 'release_building', 'release_unavailable'].includes(app.reason) && /* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */
              <button type="button" className="btn btn-outline ops-button" disabled={locked} onClick={() => confirm(app, 'retry')}>다시 시도</button>}{/* ‘다시 시도’ 버튼을 표시한다 */}
            {app.previous && <button type="button" className="btn btn-outline ops-button" disabled={locked} /* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */
              onClick={() => confirm(app, 'rollback')}>이전 버전으로</button>}{/* 자동 배포 설정에서 클릭할 때 처리할 작업을 연결한다 */}
          </div>{/* 자동 배포 설정 영역을 닫는다 */}
        </section> /* 자동 배포 설정 구역을 닫는다 */
      })}{/* AppDeliveryPanel의 처리 범위를 닫는다 */}
    </div>{/* 자동 배포 설정 영역을 닫는다 */}
    {error && <p className="deployment-failure" role="alert">{error}</p>}{/* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */}
    <DeliveryHistory jobs={history} />{/* 자동 배포 설정에서 DeliveryHistory를 렌더링한다 */}
    <ConfirmDialog className="console-terraform-dialog" dialog={dialog} titleId={titleId} /* 자동 배포 설정에서 ConfirmDialog을 렌더링한다 */
      title={(choice ? names[choice.policy.role] : '') + (rollback ? ' 이전 버전으로 복구할까요?' : retry ? ' 배포를 다시 시도할까요?' : ' 자동 배포를 켤까요?')} /* 제목을 하위 컴포넌트에 전달한다 */
      confirmLabel={rollback ? '복구' : retry ? '다시 시도' : '자동 배포 켜기'} disabled={locked} /* confirmLabel을 하위 컴포넌트에 전달한다 */
      onConfirm={() => { if (choice) void save(choice) }}>{/* onConfirm을 하위 컴포넌트에 전달한다 */}
      <p><strong>{subtitle}</strong> · {view.vpc_id}</p>{/* subtitle를 문단에 표시한다 */}
      <p>{rollback ? '자동 배포를 끄고 ' + choice?.policy.previous?.slice(0, 7) + ' 버전으로 되돌립니다.' /* rollback을 문단에 표시한다 */
        : '가동 중인 서버에 main의 최신 빌드를 적용합니다. 다음 빌드도 자동으로 배포합니다.'}</p>{/* 자동 배포 설정 조건이 거짓일 때 사용할 값을 정한다 */}
      {choice?.policy.role === 'api' && <p>FastAPI를 한 대씩 재시작합니다. DB 구조 변경은 자동 적용하지 않습니다.</p>}{/* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */}
    </ConfirmDialog>{/* 자동 배포 설정 ConfirmDialog을 닫는다 */}
  </DeliveryCard> /* 자동 배포 설정 DeliveryCard를 닫는다 */
} /* AppDeliveryPanel의 처리 범위를 닫는다 */

const jobTones = { queued: 'muted', running: 'blue', succeeded: 'good', failed: 'bad' } satisfies Record<Job['status'], Tone> /* 자동 배포 설정의 jobTones을 정한다 */
const dayInKst = new Intl.DateTimeFormat('ko-KR', { month: '2-digit', day: '2-digit', timeZone: 'Asia/Seoul' }) /* 자동 배포 설정의 dayInKst을 정한다 */

function DeliveryCard({ children, reserve = true }: { children: ReactNode; reserve?: boolean }) { /* 자동 배포 설정의 DeliveryCard를 화면에 구성한다 */
  const headingId = useId() /* 자동 배포 설정에서 headingId를 관리할 훅을 호출한다 */
  return <section className={`deployment-latest app-delivery${reserve ? ' app-delivery-reserved' : ''}`} aria-labelledby={headingId}>{/* 자동 배포 설정 구역을 배치한다 */}
    <h3 id={headingId}>CI/CD 설정</h3>{/* 자동 배포 설정 항목 제목을 배치한다 */}
    {children}{/* children을 화면에 표시한다 */}
  </section> /* 자동 배포 설정 구역을 닫는다 */
} /* DeliveryCard의 처리 범위를 닫는다 */

export function DeliveryPlaceholder({ pending, message }: { pending: boolean; message: string }) { /* 자동 배포 설정의 DeliveryPlaceholder을 화면에 구성한다 */
  return <DeliveryCard reserve={pending}>{/* 자동 배포 설정에서 DeliveryCard를 렌더링한다 */}
    {pending ? <div className="app-delivery-placeholder" aria-busy="true"><LoadingRows label="CI/CD 설정 조회 중" count={2} /></div> /* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */
      : <p className="subtle" role="status">{message}</p>}{/* 자동 배포 설정 조건이 거짓일 때 사용할 값을 정한다 */}
  </DeliveryCard> /* 자동 배포 설정 DeliveryCard를 닫는다 */
} /* DeliveryPlaceholder의 처리 범위를 닫는다 */

function DeliveryHistory({ jobs }: { jobs: Job[] }) { /* 자동 배포 설정의 DeliveryHistory를 화면에 구성한다 */
  return <details className="deployment-disclosure app-delivery-history">{/* 자동 배포 설정 상세 영역을 배치한다 */}
    <summary><span>최근 배포 기록{jobs.length > 0 && <small> {jobs.length}건</small>}</span>{/* 자동 배포 설정 펼침 제목을 배치한다 */}
      <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" />{/* 자동 배포 설정의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    </summary>{/* 자동 배포 설정 펼침 제목을 닫는다 */}
    {jobs.length ? <table aria-label="최근 앱 배포 기록">{/* 표시 조건에 맞는 자동 배포 설정 내용만 렌더링한다 */}
      <thead><tr><th scope="col">시각 (KST)</th><th scope="col">서비스</th><th scope="col">버전</th><th scope="col">상태</th></tr></thead>{/* ‘시각 (KST)’ 표 머리글을 표시한다 */}
      <tbody>{jobs.map(job => { /* 자동 배포 설정 표 본문을 배치한다 */
        const at = Date.parse(job.updated) /* parse 호출 결과를 시각 값으로 사용한다 */
        const label = labels[job.status] /* 지정한 위치에서 라벨을 읽는다 */
        const icon = job.status === 'running' ? LoaderCircle : job.status === 'queued' ? Clock3 : undefined /* 아이콘 값을 결정할 조건을 비교한다 */
        return <tr key={job.id}>{/* 자동 배포 설정 행을 배치한다 */}
          <td>{Number.isFinite(at) ? <time className="mono" dateTime={job.updated} title={`${formatDateTime(at)} KST`}>{/* 자동 배포 설정 셀을 배치한다 */}
            <span>{dayInKst.format(at)}</span><span>{formatTime(at)}</span>{/* 자동 배포 설정 문구를 배치한다 */}
          </time> : '—'}</td>{/* 자동 배포 설정 시각을 닫는다 */}
          <td>{names[job.role]}</td><td><Commit role={job.role} value={job.revision} /></td>{/* 자동 배포 설정 셀을 배치한다 */}
          <td><span className="app-delivery-job-status" title={label}><StatusMark tone={jobTones[job.status]} icon={icon} /><span className="app-delivery-status-text">{label}</span></span></td>{/* 라벨을 셀에 표시한다 */}
        </tr> /* 자동 배포 설정 행을 닫는다 */
      })}</tbody>{/* DeliveryHistory의 처리 단계를 마친다 */}
    </table> : <p className="app-delivery-empty subtle">아직 앱 배포 기록이 없습니다.</p>}{/* 자동 배포 설정 표를 닫는다 */}
  </details> /* 자동 배포 설정 상세 영역을 닫는다 */
} /* DeliveryHistory의 처리 범위를 닫는다 */
