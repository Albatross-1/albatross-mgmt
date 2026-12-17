import { Box, ExternalLink, History, X } from 'lucide-react' /* 하단 정보에 쓸 아이콘을 선택한다 */
import { useEffect, useId, useRef, useState } from 'react' /* 하단 정보에 필요한 React 기능을 불러온다 */
import { requestJson } from '../api/client' /* 하단 정보에 필요한 client 모듈을 불러온다 */
import { formatDateTime } from '../utils/time' /* 하단 정보에 필요한 time 모듈을 불러온다 */
import { Dialog } from './Dialog' /* 하단 정보에 필요한 Dialog 모듈을 불러온다 */
import { LoadingRows } from './PanelLoading' /* 하단 정보에 필요한 PanelLoading 모듈을 불러온다 */
import { paginate } from './pagination' /* 하단 정보에 필요한 pagination 모듈을 불러온다 */
import { RecordPager } from './RecordPager' /* 하단 정보에 필요한 RecordPager 모듈을 불러온다 */
import { imageLabels, imageRoles, parseReleases } from './consoleReleases' /* 하단 정보에 필요한 consoleReleases 모듈을 불러온다 */
import type { ConsoleRelease } from './consoleReleases' /* consoleReleases에서 타입 정보만 가져온다 */
import './consoleFooter.css' /* 하단 정보 화면에 consoleFooter.css 스타일을 적용한다 */

const titles = { images: '이미지 정보', history: '업데이트 이력', privacy: '개인정보 처리방침', terms: '이용약관' } /* 하단 정보의 titles을 정한다 */
type Section = keyof typeof titles /* 하단 정보에서 사용할 Section 타입을 정의한다 */
const repository = 'https://github.com/Albatross-1/albatross-mgmt' /* 하단 정보의 저장소를 정한다 */

function ReleaseDetails({ releases, history }: { releases: ConsoleRelease[]; history: boolean }) { /* 하단 정보에서 상세 내역을 해제한다 */
  const [page, setPage] = useState(0) /* 페이지를 화면 상태로 두고 갱신 함수를 받는다 */
  const current = releases[0] /* 지정한 위치에서 현재를 읽는다 */
  if (!current) return <p>아직 이 VM에서 확인한 팀 릴리스가 없습니다.</p> /* 현재 조건에 해당하면 여기서 결과를 반환한다 */
  if (!history) return <>{/* 이력 조건에 해당하면 여기서 결과를 반환한다 */}
    <p>이 VM에 마지막으로 적용한 팀 릴리스 <strong>{current.version}</strong></p>{/* ‘이 VM에 마지막으로 적용한 팀 릴리스’ 문단을 표시한다 */}
    <dl className="console-image-list">{imageRoles.map(role => <div key={role}>{/* 하단 정보 설명 목록을 배치한다 */}
      <dt>{imageLabels[role]}</dt>{/* 하단 정보 항목명을 배치한다 */}
      <dd><code>{current.images[role].split('@')[0]}</code></dd>{/* 하단 정보 항목값을 배치한다 */}
    </div>)}</dl>{/* 하단 정보 영역을 닫는다 */}
    <details><summary>이미지 식별자 보기</summary>{/* ‘이미지 식별자 보기’ 상세 영역을 표시한다 */}
      {imageRoles.map(role => <p key={role}>{imageLabels[role]}<br /><code>{current.images[role].split('@')[1]}</code></p>)}{/* 이미지 역할 목록을 순서대로 화면에 표시한다 */}
    </details>{/* 하단 정보 상세 영역을 닫는다 */}
    <a className="console-release-link" href={repository + '/commit/' + current.source} target="_blank" rel="noreferrer">{/* 하단 정보 링크를 배치한다 */}
      GitHub에서 소스 보기 <ExternalLink size={15} aria-hidden="true" /></a>{/* ‘에서 소스 보기’ 문구를 하단 정보에 포함한다 */}
  </> /* 하단 정보에서 여러 요소를 추가 태그 없이 묶는다 */
  const slice = paginate(releases, page, 5) /* paginate 호출 결과를 slice 값으로 사용한다 */
  return <>{/* 하단 정보에 표시할 요소를 반환한다 */}
    <p>이 VM에서 기록을 시작한 뒤 확인한 팀 릴리스입니다. 최근 20건까지 보관합니다.</p>{/* 하단 정보 문단을 배치한다 */}
    <ol className="console-release-list">{slice.items.map((release, index) => /* 하단 정보 순서 목록을 배치한다 */
      <li key={release.confirmed_at + release.version}>{/* 하단 정보 목록 항목을 배치한다 */}
        <div><strong>{release.version}</strong>{slice.first + index === 0 && <span>최근 적용</span>}{/* ‘최근 적용’ 영역을 표시한다 */}
          <time dateTime={release.confirmed_at}>{formatDateTime(Date.parse(release.confirmed_at))} KST 확인</time>{/* 하단 정보 시각을 배치한다 */}
        </div>{/* 하단 정보 영역을 닫는다 */}
        <a className="console-release-link" href={repository + '/releases/tag/' + release.version} /* 하단 정보 링크를 배치한다 */
          target="_blank" rel="noreferrer" aria-label={release.version + ' 변경 사항 보기'}>{/* 하단 정보의 대상을 정한다 */}
          변경 사항 <ExternalLink size={15} aria-hidden="true" /></a>{/* ‘변경 사항’ 문구를 하단 정보에 포함한다 */}
      </li>)}</ol>{/* 하단 정보 목록 항목을 닫는다 */}
    <RecordPager label="업데이트 이력" page={slice.page} pages={slice.pages} onPage={setPage} />{/* 하단 정보에서 RecordPager을 렌더링한다 */}
  </> /* 하단 정보에서 여러 요소를 추가 태그 없이 묶는다 */
} /* ReleaseDetails의 처리 범위를 닫는다 */

function ConsolePolicy({ privacy }: { privacy: boolean }) { /* 하단 정보의 ConsolePolicy를 화면에 구성한다 */
  return privacy ? <>{/* 하단 정보 처리 결과를 호출부에 반환한다 */}
    <p>Albatross는 팀원이 각자 관리하는 VM에서 실행하는 인프라 관리 콘솔입니다.</p>{/* 하단 정보 문단을 배치한다 */}
    <h3>처리하는 정보</h3>{/* ‘처리하는 정보’ 항목 제목을 표시한다 */}
    <p>로그인 계정과 세션은 접근 권한을 확인할 때 씁니다. AWS 계정과 리소스 정보, 배포 기록, 점검 결과는 운영 상태 확인과 장애 대응에 씁니다.</p>{/* 하단 정보 문단을 배치한다 */}
    <h3>보관과 문의</h3>{/* ‘보관과 문의’ 항목 제목을 표시한다 */}
    <p>관리 기록은 해당 VM의 저장소에 남습니다. 업데이트 이력에는 릴리스와 확인 시각을 기록합니다. 기록을 열람하거나 삭제하려면 해당 VM 관리자에게 문의하세요.</p>{/* 하단 정보 문단을 배치한다 */}
  </> : <>{/* 하단 정보에서 여러 요소를 추가 태그 없이 묶는다 */}
    <p>이 콘솔은 팀에서 권한을 부여한 계정과 인프라에만 사용하세요.</p>{/* 하단 정보 문단을 배치한다 */}
    <h3>작업 전 확인</h3>{/* ‘작업 전 확인’ 항목 제목을 표시한다 */}
    <p>적용, 삭제, 서비스 중지, 모의 장애는 실제 AWS 자원과 서비스에 영향을 줍니다. 계정과 리전, 선택한 VPC를 먼저 확인하세요.</p>{/* 하단 정보 문단을 배치한다 */}
    <h3>계정과 비용</h3>{/* ‘계정과 비용’ 항목 제목을 표시한다 */}
    <p>인증 정보와 점검 보고서는 권한이 있는 팀원에게만 공유하세요. AWS 자원을 사용하면 연결한 계정에 비용이 청구될 수 있습니다.</p>{/* 하단 정보 문단을 배치한다 */}
  </> /* 하단 정보에서 여러 요소를 추가 태그 없이 묶는다 */
} /* ConsolePolicy의 처리 범위를 닫는다 */

export function ConsoleFooter({ dev }: { dev: boolean }) { /* 하단 정보의 ConsoleFooter을 화면에 구성한다 */
  const [section, setSection] = useState<Section>() /* 구역을 화면 상태로 두고 갱신 함수를 받는다 */
  const [releases, setReleases] = useState<ConsoleRelease[] | null>() /* releases을 화면 상태로 두고 갱신 함수를 받는다 */
  const [attempt, setAttempt] = useState(0) /* attempt을 화면 상태로 두고 갱신 함수를 받는다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const title = useId() /* 하단 정보에서 제목을 관리할 훅을 호출한다 */

  useEffect(() => { /* 하단 정보 상태와 외부 동작을 동기화한다 */
    if (dev) return /* dev 조건에 따라 하단 정보 처리를 나눈다 */
    const controller = new AbortController() /* 하단 정보 요청을 취소할 제어 객체를 만든다 */
    requestJson<unknown>('/api/management/releases', '업데이트 기록을 읽지 못했습니다.', { /* ‘업데이트 기록을 읽지 못했습니다’ 문구를 하단 정보에 포함한다 */
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
    }).then(parseReleases).then(data => { /* 하단 정보에서 사용할 콜백의 입력과 동작을 지정한다 */
      if (!controller.signal.aborted) setReleases(data) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).catch(() => { if (!controller.signal.aborted) setReleases(null) }) /* 하단 정보 비동기 요청이 실패한 경우를 처리한다 */
    return () => controller.abort() /* 이전 하단 정보 요청을 중단한다 */
  }, [dev, attempt]) /* 하단 정보에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 하단 정보 상태와 외부 동작을 동기화한다 */
    if (section) dialog.current?.showModal() /* 구역 조건에 따라 하단 정보 처리를 나눈다 */
  }, [section]) /* 하단 정보에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function reload() { /* 하단 정보에서 reload 작업을 처리한다 */
    setReleases(undefined) /* Releases을 새 상태로 갱신한다 */
    setAttempt(n => n + 1) /* Attempt을 새 상태로 갱신한다 */
  } /* reload의 처리 범위를 닫는다 */

  return <footer className="console-footer">{/* 하단 정보 바닥글을 배치한다 */}
    <div className="console-footer-inner">{/* 하단 정보 영역을 배치한다 */}
      <div className="console-footer-brand">{/* 하단 정보 영역을 배치한다 */}
        <img src="/albatross.svg" alt="" width="22" height="22" />{/* 하단 정보 img을 배치한다 */}
        <strong>Albatross</strong>{/* 하단 정보 강조 문구를 배치한다 */}
        <span>{dev ? '데모' : releases?.[0]?.version ?? '관리 콘솔'}</span>{/* dev를 문구에 표시한다 */}
      </div>{/* 하단 정보 영역을 닫는다 */}
      <nav aria-label="콘솔 정보">{/* 하단 정보 탐색 메뉴를 배치한다 */}
        {!dev && <>{/* 표시 조건에 맞는 하단 정보 내용만 렌더링한다 */}
          <button type="button" onClick={() => setSection('images')}><Box size={16} aria-hidden="true" />이미지 정보</button>{/* ‘이미지 정보’ 버튼을 표시한다 */}
          <button type="button" onClick={() => setSection('history')}><History size={16} aria-hidden="true" />업데이트 이력</button>{/* ‘업데이트 이력’ 버튼을 표시한다 */}
        </>}{/* 하단 정보에서 여러 요소를 추가 태그 없이 묶는다 */}
        <button type="button" onClick={() => setSection('privacy')}>개인정보 처리방침</button>{/* ‘개인정보 처리방침’ 버튼을 표시한다 */}
        <button type="button" onClick={() => setSection('terms')}>이용약관</button>{/* ‘이용약관’ 버튼을 표시한다 */}
      </nav>{/* 하단 정보 탐색 메뉴를 닫는다 */}
    </div>{/* 하단 정보 영역을 닫는다 */}
    {section && <Dialog ref={dialog} className="console-footer-dialog" aria-labelledby={title} onClose={() => setSection(undefined)}>{/* 표시 조건에 맞는 하단 정보 내용만 렌더링한다 */}
      <header><h2 id={title}>{titles[section]}</h2>{/* 하단 정보 머리글을 배치한다 */}
        <button type="button" aria-label="닫기" onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>{/* 하단 정보 작업 버튼을 화면에 배치한다 */}
      </header>{/* 하단 정보 머리글을 닫는다 */}
      {section === 'privacy' || section === 'terms' ? <ConsolePolicy privacy={section === 'privacy'} /> /* 표시 조건에 맞는 하단 정보 내용만 렌더링한다 */
        : releases === undefined ? <LoadingRows label="이 VM의 릴리스 확인 중" /> /* 하단 정보 조건이 거짓일 때 사용할 값을 정한다 */
        : releases === null ? <p role="alert">이 VM의 업데이트 이력을 읽지 못했습니다.{' '}{/* 하단 정보 조건이 거짓일 때 사용할 값을 정한다 */}
          <button type="button" className="btn btn-text ops-button" onClick={reload}>다시 조회</button></p> /* ‘다시 조회’ 버튼을 표시한다 */
        : <ReleaseDetails key={section} history={section === 'history'} releases={releases} />}{/* 하단 정보 조건이 거짓일 때 사용할 값을 정한다 */}
      {section === 'history' && releases && <div className="button-group">{/* 표시 조건에 맞는 하단 정보 내용만 렌더링한다 */}
        <button type="button" className="btn btn-text ops-button" onClick={reload}>새로고침</button>{/* ‘새로고침’ 버튼을 표시한다 */}
      </div>}{/* 하단 정보 영역을 닫는다 */}
    </Dialog>}{/* 하단 정보 Dialog을 닫는다 */}
  </footer> /* 하단 정보 바닥글을 닫는다 */
} /* ConsoleFooter의 처리 범위를 닫는다 */
