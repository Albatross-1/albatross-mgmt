import { useEffect, useRef, useState } from 'react' /* 수동 복구에 필요한 React 기능을 불러온다 */
import { /* 수동 복구에 필요한 import { 모듈을 불러온다 */
  canStartEc2, recoveryActions, recoveryPath, recoveryReason, recoveryRequest, recoveryRunLabel, recoveryRunMessage, /* canStartEc2를 관련 항목에 포함한다 */
  saveRecoveryPolicy, saveServerMode, submitRecovery, /* saveRecoveryPolicy를 관련 항목에 포함한다 */
} from './manualRecovery' /* 수동 복구의 처리 단계를 마친다 */
import type { RecoveryAction, RecoveryPolicy, RecoveryTarget } from './manualRecovery' /* manualRecovery에서 타입 정보만 가져온다 */
import { healthPollInterval } from '../../observations/serviceHealth' /* 수동 복구에 필요한 serviceHealth 모듈을 불러온다 */
import { usePageVisible } from '../../observations/visibility' /* 수동 복구에 필요한 visibility 모듈을 불러온다 */
import { RotateCw, Wrench, ShieldCheck } from 'lucide-react' /* 수동 복구에 쓸 아이콘을 선택한다 */
import { DrillPanel } from './DrillPanel' /* 수동 복구에 필요한 DrillPanel 모듈을 불러온다 */
import { activeDrill, type DrillHistory } from './drills' /* 수동 복구에 필요한 drills 모듈을 불러온다 */
import './recovery.css' /* 수동 복구 화면에 recovery.css 스타일을 적용한다 */

export function useRecoveryQuery<T>(path?: string, scope = path, accept?: (data: T) => boolean) { /* 수동 복구에서 복구 조회를 관리한다 */
  const [result, setResult] = useState<{ scope?: string; path: string; data?: T; error?: string }>() /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  const visible = usePageVisible() /* 수동 복구에서 표시 여부를 관리할 훅을 호출한다 */
  const [revision, setRevision] = useState(0) /* 리비전을 화면 상태로 두고 갱신 함수를 받는다 */
  const [settledRevision, setSettledRevision] = useState(0) /* settledRevision을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 수동 복구 상태와 외부 동작을 동기화한다 */
    if (!path || !visible) return /* 경로 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 수동 복구 요청을 취소할 제어 객체를 만든다 */
    let timer: number | undefined /* let을 useRecoveryQuery 처리에 사용한다 */
    async function poll(url: string) { /* URL을 받아 수동 복구의 poll 작업을 처리한다 */
      try { /* 수동 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const data = await recoveryRequest<T>(url, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) }) /* 비동기 작업을 마친 뒤 데이터를 받는다 */
        if (accept && !accept(data)) throw new Error('선택한 VPC의 복구 기록을 확인할 수 없습니다.') /* accept 조건에 따라 수동 복구 처리를 나눈다 */
        if (!controller.signal.aborted) setResult({ scope, path: url, data }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* 수동 복구에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          setResult((previous) => ({ scope, path: url, data: previous?.scope === scope && previous?.path === url ? previous.data : undefined, /* 결과를 새 상태로 갱신한다 */
            error: error instanceof Error ? error.message : '복구 상태 조회 실패' })) /* 오류 값에 표시할 문구를 연결한다 */
        } /* poll의 처리 범위를 닫는다 */
      } /* poll의 처리 범위를 닫는다 */
      if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        setSettledRevision(revision) /* SettledRevision을 새 상태로 갱신한다 */
        timer = window.setTimeout(() => void poll(url), healthPollInterval) /* 타이머 타이머로 다음 처리를 예약한다 */
      } /* poll의 처리 범위를 닫는다 */
    } /* poll의 처리 범위를 닫는다 */
    void poll(path) /* 수동 복구 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 수동 복구 예약을 취소해 중복 실행을 막는다 */
  }, [path, scope, revision, visible, accept]) /* 수동 복구에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return { /* 수동 복구 처리 결과를 호출부에 반환한다 */
    data: result?.scope === scope && result?.path === path ? result?.data : undefined, /* 데이터 항목에 대응하는 값을 지정한다 */
    error: result?.scope === scope && result?.path === path ? result?.error : undefined, /* 오류 항목에 대응하는 값을 지정한다 */
    refreshing: revision !== settledRevision, /* refreshing 항목에 대응하는 값을 지정한다 */
    refresh: () => setRevision((value) => value + 1), /* refresh 호출에 필요한 인수를 정한다 */
  } /* useRecoveryQuery의 처리 범위를 닫는다 */
} /* useRecoveryQuery의 처리 범위를 닫는다 */

export function ManualRecoveryControl({ stackId, vpc, instanceId, name, fallbackAction, servicePolicy, renderDemo, blocked = false, demoOnly = false }: { /* 수동 복구의 ManualRecoveryControl을 화면에 구성한다 */
  renderDemo?: (serviceButton: React.ReactNode, busy: boolean, mode?: string) => React.ReactNode /* renderDemo 호출에 필요한 인수를 정한다 */
  blocked?: boolean /* blocked 항목에 대응하는 값을 지정한다 */
  demoOnly?: boolean /* demoOnly 항목에 대응하는 값을 지정한다 */
  stackId: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  vpc: string /* VPC 항목에 대응하는 값을 지정한다 */
  instanceId: string /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  fallbackAction: RecoveryAction /* fallbackAction 항목에 대응하는 값을 지정한다 */
  servicePolicy?: 'web' | 'api' | 'db' | 'db_standby' /* 서비스 정책 항목에 대응하는 값을 지정한다 */
}) { /* ManualRecoveryControl의 처리 단계를 마친다 */
  const query = useRecoveryQuery<RecoveryTarget>(recoveryPath(stackId) + '/targets?instance_id=' + encodeURIComponent(instanceId)) /* 수동 복구에서 조회를 관리할 훅을 호출한다 */
  const target = query.data?.vpc === vpc && query.data.instance_id === instanceId ? query.data : undefined /* 대상 값을 결정할 조건을 비교한다 */
  const drills = useRecoveryQuery<DrillHistory>(servicePolicy ? recoveryPath(stackId) + '/drills?instance_id=' + encodeURIComponent(instanceId) : undefined) /* 수동 복구에서 훈련 목록을 관리할 훅을 호출한다 */
  const history = drills.data?.vpc === vpc ? drills.data : undefined /* 이력 값을 결정할 조건을 비교한다 */
  const locked = Boolean(history?.items.some(activeDrill)) /* locked 조건을 만족하는 항목을 찾는다 */
  const waiting = history?.items[0]?.status === 'waiting' /* waiting 값을 결정할 조건을 비교한다 */
  const [requesting, setRequesting] = useState(false) /* requesting을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState<string>() /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const requestKey = useRef<{ action: RecoveryAction; key: string; demoId?: string }>(null) /* 렌더링 사이에 요청 키를 보관할 참조를 만든다 */
  const action = target?.action /* 수동 복구의 작업을 정한다 */
  const demoId = target?.manual_demo_id ?? undefined /* 수동 복구의 모의 장애 ID를 정한다 */
  const run = target?.runs[0] /* 수동 복구의 실행을 정한다 */
  const policy = servicePolicy ? target?.policy : undefined /* 조건에 맞춰 정책을 선택한다 */

  async function runRecovery() { /* 수동 복구에서 복구를 실행한다 */
    if (!action || requesting || !window.confirm(`${name} (${instanceId})에서 ${recoveryActions[action]} 작업을 실행하시겠습니까?`)) return /* 작업 조건이 성립하지 않는 경우를 처리한다 */
    setRequesting(true) /* Requesting을 새 상태로 갱신한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    try { /* 수동 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
      let request = requestKey.current /* 수동 복구의 요청을 정한다 */
      if (request?.action !== action || request.demoId !== demoId) { /* 요청 값이 비교 기준과 일치하는지 확인한다 */
        request = { action, demoId, key: crypto.randomUUID() } /* 수동 복구의 요청을 정한다 */
        requestKey.current = request /* 수동 복구의 requestKey.current을 정한다 */
      } /* runRecovery의 처리 범위를 닫는다 */
      await submitRecovery(stackId, instanceId, action, request.key, demoId) /* 수동 복구에서 submitRecovery를 호출한다 */
      requestKey.current = null /* requestKey.current 값이 아직 없음을 나타낸다 */
      query.refresh() /* 수동 복구에서 refresh을 호출한다 */
    } catch (failure) { /* 수동 복구에서 처리 중 발생한 오류를 받아 처리한다 */
      setError(failure instanceof Error ? failure.message : '복구 실행을 접수하지 못했습니다.') /* 오류를 새 상태로 갱신한다 */
      query.refresh() /* 수동 복구에서 refresh을 호출한다 */
    } finally { /* 수동 복구 성공 여부와 관계없이 마무리한다 */
      setRequesting(false) /* Requesting을 새 상태로 갱신한다 */
    } /* runRecovery의 처리 범위를 닫는다 */
  } /* runRecovery의 처리 범위를 닫는다 */

  async function togglePolicy(field: 'auto_restart' | 'maintenance') { /* 수동 복구에서 정책을 전환한다 */
    if (!policy || requesting) return /* 정책 조건이 성립하지 않는 경우를 처리한다 */
    const updated: RecoveryPolicy = { ...policy, [field]: !policy[field] } /* 수동 복구의 수정을 정한다 */
    setRequesting(true) /* Requesting을 새 상태로 갱신한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    try { /* 수동 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await saveRecoveryPolicy(stackId, instanceId, vpc, updated) /* 수동 복구에서 saveRecoveryPolicy를 호출한다 */
    } catch (failure) { /* 수동 복구에서 처리 중 발생한 오류를 받아 처리한다 */
      setError(failure instanceof Error ? failure.message : 'EC2 복구 설정을 저장하지 못했습니다.') /* 오류를 새 상태로 갱신한다 */
    } finally { /* 수동 복구 성공 여부와 관계없이 마무리한다 */
      query.refresh() /* 수동 복구에서 refresh을 호출한다 */
      setRequesting(false) /* Requesting을 새 상태로 갱신한다 */
    } /* togglePolicy의 처리 범위를 닫는다 */
  } /* togglePolicy의 처리 범위를 닫는다 */

  const mode = target?.server_mode /* 수동 복구의 실행 모드를 정한다 */
  const database = servicePolicy === 'db' || servicePolicy === 'db_standby' /* 데이터베이스 값을 결정할 조건을 비교한다 */
  const unit = servicePolicy === 'web' ? 'Nginx' : servicePolicy === 'api' ? 'FastAPI' : 'PostgreSQL' /* unit 값을 결정할 조건을 비교한다 */
  async function toggleServer() { /* 수동 복구에서 서버를 전환한다 */
    if (mode !== 'manual' && mode !== 'automatic') return /* 실행 모드 값이 비교 기준과 일치하는지 확인한다 */
    const message = mode === 'automatic' /* 메시지 값을 결정할 조건을 비교한다 */
      ? '서버 자동 복구를 끄고 수동 시작을 허용합니다. EC2가 중지되면 직접 시작해야 합니다.' /* 수동 복구 조건이 참일 때 사용할 값을 정한다 */
      : '수동 시작 태그 두 개를 제거하고 모니터링 서버의 자동 복구를 허용합니다.' /* 수동 복구 조건이 거짓일 때 사용할 값을 정한다 */
    if (!window.confirm(name + ' (' + instanceId + ')\n' + message + '\n서비스 설정은 유지됩니다.')) return /* window.confirm 조건이 성립하지 않는 경우를 처리한다 */
    setRequesting(true) /* Requesting을 새 상태로 갱신한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    try { await saveServerMode(stackId, instanceId, vpc, mode) } /* 수동 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
    catch (e) { setError(e instanceof Error ? e.message : '서버 설정을 다시 확인하세요.') } /* 수동 복구에서 setError, Error을 받아 처리한다 */
    finally { query.refresh(); setRequesting(false) } /* 수동 복구 성공 여부와 관계없이 마무리한다 */
  } /* toggleServer의 처리 범위를 닫는다 */
  const paused = Boolean(policy?.maintenance) /* Boolean 호출 결과를 paused 값으로 사용한다 */
  const busy = requesting || locked || target?.reason === 'deployment_busy' /* 작업 진행 여부 값을 결정할 조건을 비교한다 */
  const counts = target?.counts /* 수동 복구의 집계를 정한다 */
  return ( /* 수동 복구 처리 결과를 호출부에 반환한다 */
    <section className={'sr-control' + (paused ? ' is-paused' : '')} aria-label="장애 복구">{/* 수동 복구 구역을 배치한다 */}
      <header><h3>장애 복구</h3>{/* ‘장애 복구’ 머리글을 표시한다 */}
        {policy && (paused || !policy.auto_restart || !policy.automatic_available) && <span className="sr-mode">{/* 정상일 때는 아래 스위치로 상태를 한 번만 표시한다 */}
          {paused ? '점검 중' : !policy.auto_restart ? '서비스 수동 전용' : '워커 확인 필요'}{/* 점검과 수동 복구, 워커 오류는 따로 알린다 */}
        </span>}{/* 버튼을 누르기 전에 주의할 상태를 남긴다 */}
      </header>{/* 수동 복구 머리글을 닫는다 */}
      {policy && <>{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {paused && !locked && <p className="sr-hold"><Wrench size={16} />서비스 자동 복구를 보류합니다. 서버 설정은 유지됩니다.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        <div className="sr-actions sr-switches">{/* 수동 복구 영역을 배치한다 */}
          <button type="button" disabled={busy || !!blocked || !!query.error || (!policy.automatic_available && !policy.auto_restart)} /* 수동 복구 작업 버튼을 화면에 배치한다 */
            aria-pressed={policy.auto_restart} onClick={() => void togglePolicy('auto_restart')}>{/* 수동 복구에서 접근성 상태를 보조 기기에 전달한다 */}
            <span className="sr-switch" />서비스 자동 복구 {policy.auto_restart ? '켜짐' : '꺼짐'}{/* 수동 복구 문구를 배치한다 */}
          </button>{/* 수동 복구 버튼을 닫는다 */}
          <button type="button" data-server-policy={mode ?? 'unknown'} /* 수동 복구 작업 버튼을 화면에 배치한다 */
            aria-pressed={mode === 'automatic'} onClick={() => void toggleServer()} /* 수동 복구에서 접근성 상태를 보조 기기에 전달한다 */
            disabled={busy || waiting || !!blocked || !!query.error || query.refreshing || fallbackAction === 'start_ec2' /* 수동 복구에서 조작을 막을 조건을 지정한다 */
              || (mode !== 'automatic' && mode !== 'manual')}>{/* 앞 조건이 거짓이면 이 조건도 검사한다 */}
            <span className="sr-switch" />서버 자동 복구 {mode === 'automatic' ? '켜짐' : mode === 'manual' ? '꺼짐' : mode === 'custom' ? '별도 설정' : '확인 중'}{/* 수동 복구 문구를 배치한다 */}
          </button>{/* 수동 복구 버튼을 닫는다 */}
        </div>{/* 수동 복구 영역을 닫는다 */}
        {mode === 'custom' && <p className="sr-message">별도로 설정한 EC2 태그를 유지합니다. 담당자에게 확인하세요.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {database && <p className="sr-message">Patroni가 리더를 관리합니다. 서비스 복구는 중지된 멤버를 시작하고 복제 상태를 확인합니다.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        <div className="sr-actions">{/* 수동 복구 영역을 배치한다 */}
          <button type="button" aria-pressed={paused} disabled={requesting || locked} /* 수동 복구 작업 버튼을 화면에 배치한다 */
            onClick={() => void togglePolicy('maintenance')}>{/* 수동 복구에서 클릭할 때 처리할 작업을 연결한다 */}
            <Wrench size={14}/>{paused ? '점검 종료' : '점검 시작'}{/* 수동 복구에서 Wrench을 렌더링한다 */}
          </button>{/* 수동 복구 버튼을 닫는다 */}
        </div>{/* 수동 복구 영역을 닫는다 */}
      </>}{/* 수동 복구에서 여러 요소를 추가 태그 없이 묶는다 */}
      <div className="sr-actions sr-starts">{/* 수동 복구 영역을 배치한다 */}
        <button type="button" className="sr-primary" disabled={busy || !!blocked || !!query.error || !action || action === 'start_ec2'} /* 수동 복구 작업 버튼을 화면에 배치한다 */
          onClick={() => void runRecovery()}><RotateCw size={15}/>{unit} {database ? '복구' : '재시작'}</button>{/* 수동 복구에서 클릭할 때 처리할 작업을 연결한다 */}
        <button type="button" className="sr-primary" data-manual-ec2={demoId ?? 'standalone'} /* 수동 복구 작업 버튼을 화면에 배치한다 */
          disabled={busy || query.refreshing || !!query.error || !canStartEc2(target, blocked, demoOnly)} /* 수동 복구에서 조작을 막을 조건을 지정한다 */
          onClick={() => void runRecovery()}><RotateCw size={15}/>EC2 시작</button>{/* 수동 복구에서 클릭할 때 처리할 작업을 연결한다 */}
      </div>{/* 수동 복구 영역을 닫는다 */}
      <div role="status" className="sr-message">{/* 수동 복구 영역을 배치한다 */}
        {error ?? query.error ?? (target ? recoveryReason(target.reason) : '복구 가능 여부 확인 중')}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {demoId && target?.manual_until && <p>시연 기록에 연결하려면 {new Date(target.manual_until).toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour12: false })} KST 전에 EC2 시작을 누르세요.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {!demoId && policy?.auto_restart && !database && !paused && !waiting && policy.automatic_available && <p>서비스와 같은 ALB 대상이 연속 2회 응답에 실패하면 자동 복구를 시도합니다. 직접 중지하기 전에 점검을 시작하세요.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {policy && !policy.automatic_available && <p>자동 재시작을 지원하는 호스트 워커를 확인하세요.</p>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
      </div>{/* 수동 복구 영역을 닫는다 */}
      {counts && servicePolicy && <div className="sr-counts">{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        <span>서비스 복구 성공</span><strong>자동 {counts.automatic}회</strong><strong>수동 {counts.manual}회</strong>{/* ‘서비스 복구 성공’ 문구를 표시한다 */}
      </div>}{/* 수동 복구 영역을 닫는다 */}
      {target?.server_counts && <div className="sr-counts">{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        <span>서버 복구 성공</span><strong>자동 {target.server_counts.automatic}회</strong><strong>수동 {target.server_counts.manual}회</strong>{/* ‘서버 복구 성공’ 문구를 표시한다 */}
      </div>}{/* 수동 복구 영역을 닫는다 */}
      {run && <div className="sr-last">{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        {run.status === 'succeeded' && <ShieldCheck size={15}/>}{/* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */}
        <b>{run.status === 'running' || run.status === 'queued' ? '진행 중' : '최근 작업'} · {recoveryRunLabel(run)}</b> · {recoveryRunMessage(run)}{/* 수동 복구 b를 배치한다 */}
      </div>}{/* 수동 복구 영역을 닫는다 */}
      {servicePolicy && <DrillPanel stack={stackId} vpc={vpc} instance={instanceId} name={name} /* 표시 조건에 맞는 수동 복구 내용만 렌더링한다 */
        role={servicePolicy} renderDemo={renderDemo && ((button, pending) => renderDemo(button, pending || busy || !!query.error || !!blocked, mode ?? undefined))} policy={policy} /* 역할을 하위 컴포넌트에 전달한다 */
        disabled={busy || !!blocked || !!query.error || target?.reason !== 'already_healthy' || !history} /* 수동 복구에서 조작을 막을 조건을 지정한다 */
        error={drills.error} items={history?.items ?? []} count={history?.count ?? 0} /* 오류를 하위 컴포넌트에 전달한다 */
        refresh={() => { drills.refresh(); query.refresh() }}/>}{/* refresh을 하위 컴포넌트에 전달한다 */}
    </section> /* 수동 복구 구역을 닫는다 */
  ) /* ManualRecoveryControl의 인수 구성을 마친다 */
} /* ManualRecoveryControl의 처리 범위를 닫는다 */
