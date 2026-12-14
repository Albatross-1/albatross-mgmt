import { Box, ExternalLink, History, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { requestJson } from '../api/client'
import { formatDateTime } from '../utils/time'
import { Dialog } from './Dialog'
import { LoadingRows } from './PanelLoading'
import { paginate } from './pagination'
import { RecordPager } from './RecordPager'
import { imageLabels, imageRoles, parseReleases } from './consoleReleases'
import type { ConsoleRelease } from './consoleReleases'
import './consoleFooter.css'

const titles = { images: '이미지 정보', history: '업데이트 이력', privacy: '개인정보 처리방침', terms: '이용약관' }
type Section = keyof typeof titles
const repository = 'https://github.com/Albatross-1/albatross-mgmt'

function ReleaseDetails({ releases, history }: { releases: ConsoleRelease[]; history: boolean }) {
  const [page, setPage] = useState(0)
  const current = releases[0]
  if (!current) return <p>아직 이 VM에서 확인한 팀 릴리스가 없습니다.</p>
  if (!history) return <>
    <p>이 VM에 마지막으로 적용한 팀 릴리스 <strong>{current.version}</strong></p>
    <dl className="console-image-list">{imageRoles.map(role => <div key={role}>
      <dt>{imageLabels[role]}</dt>
      <dd><code>{current.images[role].split('@')[0]}</code></dd>
    </div>)}</dl>
    <details><summary>이미지 식별자 보기</summary>
      {imageRoles.map(role => <p key={role}>{imageLabels[role]}<br /><code>{current.images[role].split('@')[1]}</code></p>)}
    </details>
    <a className="console-release-link" href={repository + '/commit/' + current.source} target="_blank" rel="noreferrer">
      GitHub에서 소스 보기 <ExternalLink size={15} aria-hidden="true" /></a>
  </>
  const slice = paginate(releases, page, 5)
  return <>
    <p>이 VM에서 기록을 시작한 뒤 확인한 팀 릴리스입니다. 최근 20건까지 보관합니다.</p>
    <ol className="console-release-list">{slice.items.map((release, index) =>
      <li key={release.confirmed_at + release.version}>
        <div><strong>{release.version}</strong>{slice.first + index === 0 && <span>최근 적용</span>}
          <time dateTime={release.confirmed_at}>{formatDateTime(Date.parse(release.confirmed_at))} KST 확인</time>
        </div>
        <a className="console-release-link" href={repository + '/releases/tag/' + release.version}
          target="_blank" rel="noreferrer" aria-label={release.version + ' 변경 사항 보기'}>
          변경 사항 <ExternalLink size={15} aria-hidden="true" /></a>
      </li>)}</ol>
    <RecordPager label="업데이트 이력" page={slice.page} pages={slice.pages} onPage={setPage} />
  </>
}

function ConsolePolicy({ privacy }: { privacy: boolean }) {
  return privacy ? <>
    <p>Albatross는 팀원이 각자 관리하는 VM에서 실행하는 인프라 관리 콘솔입니다.</p>
    <h3>처리하는 정보</h3>
    <p>로그인 계정과 세션은 접근 권한을 확인할 때 씁니다. AWS 계정과 리소스 정보, 배포 기록, 점검 결과는 운영 상태 확인과 장애 대응에 씁니다.</p>
    <h3>보관과 문의</h3>
    <p>관리 기록은 해당 VM의 저장소에 남습니다. 업데이트 이력에는 릴리스와 확인 시각을 기록합니다. 기록을 열람하거나 삭제하려면 해당 VM 관리자에게 문의하세요.</p>
  </> : <>
    <p>이 콘솔은 팀에서 권한을 부여한 계정과 인프라에만 사용하세요.</p>
    <h3>작업 전 확인</h3>
    <p>적용, 삭제, 서비스 중지, 모의 장애는 실제 AWS 자원과 서비스에 영향을 줍니다. 계정과 리전, 선택한 VPC를 먼저 확인하세요.</p>
    <h3>계정과 비용</h3>
    <p>인증 정보와 점검 보고서는 권한이 있는 팀원에게만 공유하세요. AWS 자원을 사용하면 연결한 계정에 비용이 청구될 수 있습니다.</p>
  </>
}

export function ConsoleFooter({ dev }: { dev: boolean }) {
  const [section, setSection] = useState<Section>()
  const [releases, setReleases] = useState<ConsoleRelease[] | null>()
  const [attempt, setAttempt] = useState(0)
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()

  useEffect(() => {
    if (dev) return
    const controller = new AbortController()
    requestJson<unknown>('/api/management/releases', '업데이트 기록을 읽지 못했습니다.', {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]),
    }).then(parseReleases).then(data => {
      if (!controller.signal.aborted) setReleases(data)
    }).catch(() => { if (!controller.signal.aborted) setReleases(null) })
    return () => controller.abort()
  }, [dev, attempt])

  useEffect(() => {
    if (section) dialog.current?.showModal()
  }, [section])

  function reload() {
    setReleases(undefined)
    setAttempt(n => n + 1)
  }

  return <footer className="console-footer">
    <div className="console-footer-inner">
      <div className="console-footer-brand">
        <img src="/albatross.svg" alt="" width="22" height="22" />
        <strong>Albatross</strong>
        <span>{dev ? '데모' : releases?.[0]?.version ?? '관리 콘솔'}</span>
      </div>
      <nav aria-label="콘솔 정보">
        {!dev && <>
          <button type="button" onClick={() => setSection('images')}><Box size={16} aria-hidden="true" />이미지 정보</button>
          <button type="button" onClick={() => setSection('history')}><History size={16} aria-hidden="true" />업데이트 이력</button>
        </>}
        <button type="button" onClick={() => setSection('privacy')}>개인정보 처리방침</button>
        <button type="button" onClick={() => setSection('terms')}>이용약관</button>
      </nav>
    </div>
    {section && <Dialog ref={dialog} className="console-footer-dialog" aria-labelledby={title} onClose={() => setSection(undefined)}>
      <header><h2 id={title}>{titles[section]}</h2>
        <button type="button" aria-label="닫기" onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>
      </header>
      {section === 'privacy' || section === 'terms' ? <ConsolePolicy privacy={section === 'privacy'} />
        : releases === undefined ? <LoadingRows label="이 VM의 릴리스 확인 중" />
        : releases === null ? <p role="alert">이 VM의 업데이트 이력을 읽지 못했습니다.{' '}
          <button type="button" className="btn btn-text ops-button" onClick={reload}>다시 조회</button></p>
        : <ReleaseDetails key={section} history={section === 'history'} releases={releases} />}
      {section === 'history' && releases && <div className="button-group">
        <button type="button" className="btn btn-text ops-button" onClick={reload}>새로고침</button>
      </div>}
    </Dialog>}
  </footer>
}
