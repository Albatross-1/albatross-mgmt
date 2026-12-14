import type { AuditRun } from './auditApi'

export const auditStages = {
  discovering: 'OS·서비스 확인',
  staging: '스크립트 전송',
  checking: 'Ansible 점검',
  collecting: '결과 수집',
} satisfies Record<NonNullable<AuditRun['progress']>['stage'], string>

const requestLimit = 10 // StartScans.node_ids
// Only complete, successful /runs reads count toward this limit.
const missingLimit = 3

// Each POST is atomic. Do not retry a write if its response was lost.
export async function submitScans(nodeIds: string[], post: (ids: string[]) => Promise<AuditRun[]>) {
  const accepted: AuditRun[] = []
  const targets = [...new Set(nodeIds)]
  for (let i = 0; i < targets.length; i += requestLimit) {
    const ids = targets.slice(i, i + requestLimit)
    try {
      const runs = await post(ids)
      if (!Array.isArray(runs) || runs.length !== ids.length || new Set(runs.map((r) => r.id)).size !== ids.length ||
          new Set(runs.map((r) => r.node_id)).size !== ids.length ||
          runs.some((r) => !r.id || r.kind !== 'scan' || !ids.includes(r.node_id))) {
        throw new Error('서버별 점검 접수 내역을 확인하세요.')
      }
      accepted.push(...runs)
    } catch (error) {
      if (!accepted.length) throw error
      const reason = error instanceof Error ? error.message : '점검 상태를 확인하세요.'
      return { accepted, total: targets.length, error: `선택한 ${targets.length}대 중 ${accepted.length}대만 접수를 확인했습니다. ${reason}` }
    }
  }
  return { accepted, total: targets.length }
}

export function beginBatch(accepted: AuditRun[], total = accepted.length) {
  return {
    id: 'audit:' + accepted[0].id,
    total,
    jobs: accepted.map((run) => ({ run, missing: 0 })),
  }
}
export type AuditBatch = ReturnType<typeof beginBatch>

function finished(run: AuditRun) {
  return run.state === 'succeeded' || run.state === 'failed'
}

// A later job for the same server can replace its previous result in /runs.
// Never attribute that result to this selection or forget a confirmed result.
export function updateBatch(batch: AuditBatch, byId: ReadonlyMap<string, AuditRun>): AuditBatch {
  const jobs = batch.jobs.map((job) => {
    if (finished(job.run)) return job
    const run = byId.get(job.run.id)
    if (!run || run.node_id !== job.run.node_id) return { ...job, missing: job.missing + 1 }
    return { run, missing: 0 }
  })
  return { ...batch, jobs }
}

export function batchNotice({ id, total, jobs }: AuditBatch, delayed = false) {
  const completed = jobs.filter(({ run }) => finished(run)).length
  const failed = jobs.filter(({ run }) => run.state === 'failed').length
  const unknown = jobs.filter(({ missing }) => missing >= missingLimit).length
  const unconfirmed = total - jobs.length
  const pending = completed + unknown < jobs.length
  const single = total === 1 ? jobs[0].run : undefined
  const unavailable = unknown + unconfirmed > 0
  const status = pending ? 'pending' : unavailable || failed ? 'error' : 'success'
  const title = pending ? 'CCE 점검 진행 중'
    : unavailable ? 'CCE 점검 결과 확인 필요'
    : failed === total ? 'CCE 점검 실행 실패'
    : failed ? 'CCE 점검 일부 실행 실패' : 'CCE 점검 완료'

  const pieces = [single ? single.node_name : `서버 ${completed}/${total}대 · ${Math.floor(completed * 100 / total)}%`]
  if (pending && delayed) pieces.push('조회 지연')
  else if (pending && single) pieces.push(single.progress ? auditStages[single.progress.stage] : single.state === 'queued' ? '대기' : '실행 중')
  if (!single && failed) pieces.push(`실패 ${failed}대`)
  if (unconfirmed) pieces.push(`접수 미확인 ${unconfirmed}대`)
  if (unknown && !single) pieces.push(`결과 미확인 ${unknown}대`)
  return { id, title, subtitle: pieces.join(' · '), status, progress: pending ? { completed, total } : undefined } as const
}
