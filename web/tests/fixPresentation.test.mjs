import assert from 'node:assert/strict'
import test from 'node:test'
import { fixNeedsConsent, fixNodeNotice, fixOutcomeNotice } from '../src/features/audit/fixPresentation.ts'

const partial = { outcome: 'incomplete', reason_code: 'manual_action_required', changed: true, backup_id: '20261211T000000Z.aA012345' }
const skipped = { outcome: 'no_change', reason_code: 'standby_skipped', changed: false, backup_id: null }

test('consent follows the description or the DBMS plan', () => {
  const free = { requires_consent: false }
  assert.equal(fixNeedsConsent('D-26', free, { consent_required: true }), true)
  assert.equal(fixNeedsConsent('D-26', free, { consent_required: false }), false)
  assert.equal(fixNeedsConsent('D-26', free, null), false)
  assert.equal(fixNeedsConsent('D-02', { requires_consent: true }, null), true)
})

test('node guidance separates primary-only and per-node controls', () => {
  for (const code of ['D-02', 'D-03']) assert.match(fixNodeNotice(code), /^primary에서 실행/)
  for (const code of ['D-08', 'D-14', 'D-26']) assert.match(fixNodeNotice(code), /primary와 standby에서 각각/)
  for (const code of ['D-01', 'U-16', 'WEB-16']) assert.equal(fixNodeNotice(code), undefined)
})

test('partial and skipped DBMS results are named', () => {
  assert.equal(fixOutcomeNotice('D-26', partial).label, '부분 적용')
  assert.equal(fixOutcomeNotice('D-02', skipped).label, '건너뜀')
  assert.equal(fixOutcomeNotice('D-26', { ...partial, changed: false, backup_id: null }), undefined)
  assert.equal(fixOutcomeNotice('D-26', null), undefined)
})

test('UNIX fixes keep their existing consent and result display', () => {
  assert.equal(fixNeedsConsent('U-16', { requires_consent: false }, { consent_required: true }), false)
  assert.equal(fixNeedsConsent('U-01', { requires_consent: true }, null), true)
  assert.equal(fixOutcomeNotice('U-16', partial), undefined)
  assert.equal(fixOutcomeNotice('U-16', skipped), undefined)
})
