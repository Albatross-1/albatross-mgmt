import type { AuditRun } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */

export const auditStages = { /* 일괄 점검의 auditStages을 정한다 */
  discovering: 'OS·서비스 확인', /* discovering 항목에 대응하는 값을 지정한다 */
  staging: '스크립트 전송', /* staging 값에 표시할 문구를 연결한다 */
  checking: 'Ansible 점검', /* checking 항목에 대응하는 값을 지정한다 */
  collecting: '결과 수집', /* collecting 값에 표시할 문구를 연결한다 */
} satisfies Record<NonNullable<AuditRun['progress']>['stage'], string> /* 일괄 점검의 처리 단계를 마친다 */

const requestLimit = 10 // StartScans.node_ids /* 일괄 점검의 요청 한도를 정한다 */
// Only complete, successful /runs reads count toward this limit.
const missingLimit = 3 /* 일괄 점검의 누락된 한도를 정한다 */

// Each POST is atomic. Do not retry a write if its response was lost.
export async function submitScans(nodeIds: string[], post: (ids: string[]) => Promise<AuditRun[]>) { /* 일괄 점검에서 scans을 접수한다 */
  const accepted: AuditRun[] = [] /* 접수 항목을 모을 빈 공간을 준비한다 */
  const targets = [...new Set(nodeIds)] /* 대상 목록 항목의 중복을 없앤다 */
  for (let i = 0; i < targets.length; i += requestLimit) { /* for을 submitScans 처리에 사용한다 */
    const ids = targets.slice(i, i + requestLimit) /* slice 호출 결과를 ID 목록 값으로 사용한다 */
    try { /* 일괄 점검 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const runs = await post(ids) /* 비동기 작업을 마친 뒤 실행 목록을 받는다 */
      if (!Array.isArray(runs) || runs.length !== ids.length || new Set(runs.map((r) => r.id)).size !== ids.length || /* Array.isArray 값이 비교 기준과 일치하는지 확인한다 */
          new Set(runs.map((r) => r.node_id)).size !== ids.length || /* 일괄 점검에서 사용할 콜백의 입력과 동작을 지정한다 */
          runs.some((r) => !r.id || r.kind !== 'scan' || !ids.includes(r.node_id))) { /* 일괄 점검에서 some를 호출한다 */
        throw new Error('서버별 점검 접수 내역을 확인하세요.') /* 일괄 점검 오류를 호출한 곳에 전달한다 */
      } /* submitScans의 처리 범위를 닫는다 */
      accepted.push(...runs) /* 접수에 항목을 추가한다 */
    } catch (error) { /* 일괄 점검에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!accepted.length) throw error /* accepted.length 조건이 성립하지 않는 경우를 처리한다 */
      const reason = error instanceof Error ? error.message : '점검 상태를 확인하세요.' /* 조건에 맞춰 사유를 선택한다 */
      return { accepted, total: targets.length, error: `선택한 ${targets.length}대 중 ${accepted.length}대만 접수를 확인했습니다. ${reason}` } /* 일괄 점검 처리 결과를 호출부에 반환한다 */
    } /* submitScans의 처리 범위를 닫는다 */
  } /* submitScans의 처리 범위를 닫는다 */
  return { accepted, total: targets.length } /* 일괄 점검 처리 결과를 호출부에 반환한다 */
} /* submitScans의 처리 범위를 닫는다 */

export function beginBatch(accepted: AuditRun[], total = accepted.length) { /* 접수, 합계를 받아 일괄 점검의 beginBatch 작업을 처리한다 */
  return { /* 일괄 점검 처리 결과를 호출부에 반환한다 */
    id: 'audit:' + accepted[0].id, /* ID 항목에 대응하는 값을 지정한다 */
    total, /* 합계를 관련 항목에 포함한다 */
    jobs: accepted.map((run) => ({ run, missing: 0 })), /* 작업 목록 항목에 대응하는 값을 지정한다 */
  } /* beginBatch의 처리 범위를 닫는다 */
} /* beginBatch의 처리 범위를 닫는다 */
export type AuditBatch = ReturnType<typeof beginBatch> /* 일괄 점검에서 사용할 AuditBatch 타입을 정의한다 */

function finished(run: AuditRun) { /* 실행을 받아 일괄 점검의 finished 작업을 처리한다 */
  return run.state === 'succeeded' || run.state === 'failed' /* 일괄 점검의 조건 충족 여부를 반환한다 */
} /* finished의 처리 범위를 닫는다 */

// A later job for the same server can replace its previous result in /runs.
// Never attribute that result to this selection or forget a confirmed result.
export function updateBatch(batch: AuditBatch, byId: ReadonlyMap<string, AuditRun>): AuditBatch { /* 일괄 점검에서 batch을 갱신한다 */
  const jobs = batch.jobs.map((job) => { /* 각 항목을 변환해 작업 목록을 만든다 */
    if (finished(job.run)) return job /* 종료 조건에 해당하면 여기서 결과를 반환한다 */
    const run = byId.get(job.run.id) /* get 호출 결과를 실행 값으로 사용한다 */
    if (!run || run.node_id !== job.run.node_id) return { ...job, missing: job.missing + 1 } /* 실행 조건에 해당하면 여기서 결과를 반환한다 */
    return { run, missing: 0 } /* 일괄 점검 처리 결과를 호출부에 반환한다 */
  }) /* updateBatch의 처리 범위를 닫는다 */
  return { ...batch, jobs } /* 일괄 점검 처리 결과를 호출부에 반환한다 */
} /* updateBatch의 처리 범위를 닫는다 */

export function batchNotice({ id, total, jobs }: AuditBatch, delayed = false) { /* 합계, 작업 목록을 받아 일괄 점검의 batchNotice 작업을 처리한다 */
  const completed = jobs.filter(({ run }) => finished(run)).length /* 완료 조건에 맞는 항목만 남긴다 */
  const failed = jobs.filter(({ run }) => run.state === 'failed').length /* 실패 조건에 맞는 항목만 남긴다 */
  const unknown = jobs.filter(({ missing }) => missing >= missingLimit).length /* 미확인 조건에 맞는 항목만 남긴다 */
  const unconfirmed = total - jobs.length /* 항목 수를 읽어 unconfirmed 계산에 쓴다 */
  const pending = completed + unknown < jobs.length /* 대기 중인 값을 결정할 조건을 비교한다 */
  const single = total === 1 ? jobs[0].run : undefined /* single 값을 결정할 조건을 비교한다 */
  const unavailable = unknown + unconfirmed > 0 /* unavailable 값을 결정할 조건을 비교한다 */
  const status = pending ? 'pending' : unavailable || failed ? 'error' : 'success' /* 상태 값을 결정할 조건을 비교한다 */
  const title = pending ? 'CCE 점검 진행 중' /* 조건에 맞춰 제목을 선택한다 */
    : unavailable ? 'CCE 점검 결과 확인 필요' /* 일괄 점검 조건이 거짓일 때 사용할 값을 정한다 */
    : failed === total ? 'CCE 점검 실행 실패' /* 일괄 점검 조건이 거짓일 때 사용할 값을 정한다 */
    : failed ? 'CCE 점검 일부 실행 실패' : 'CCE 점검 완료' /* 일괄 점검 조건이 거짓일 때 사용할 값을 정한다 */

  const pieces = [single ? single.node_name : `서버 ${completed}/${total}대 · ${Math.floor(completed * 100 / total)}%`] /* 조건에 맞춰 pieces을 선택한다 */
  if (pending && delayed) pieces.push('조회 지연') /* 대기 중인 조건에 따라 일괄 점검 처리를 나눈다 */
  else if (pending && single) pieces.push(single.progress ? auditStages[single.progress.stage] : single.state === 'queued' ? '대기' : '실행 중') /* 대기 중인 값이 비교 기준과 일치하는지 확인한다 */
  if (!single && failed) pieces.push(`실패 ${failed}대`) /* single 조건이 성립하지 않는 경우를 처리한다 */
  if (unconfirmed) pieces.push(`접수 미확인 ${unconfirmed}대`) /* unconfirmed 조건에 따라 일괄 점검 처리를 나눈다 */
  if (unknown && !single) pieces.push(`결과 미확인 ${unknown}대`) /* 미확인 조건에 따라 일괄 점검 처리를 나눈다 */
  return { id, title, subtitle: pieces.join(' · '), status, progress: pending ? { completed, total } : undefined } as const /* 일괄 점검 처리 결과를 호출부에 반환한다 */
} /* batchNotice의 처리 범위를 닫는다 */
