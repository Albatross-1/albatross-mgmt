import test from 'node:test'
import assert from 'node:assert/strict'
import { imageRoles, parseReleases } from '../src/components/consoleReleases.ts'

const record = {
  version: 'v0.1.50-rc.1', source: 'a'.repeat(40), confirmed_at: '2026-12-14T09:01:23Z',
  images: Object.fromEntries(imageRoles.map(role => [role, 'ghcr.io/albatross-1/albatross-mgmt-' +
    (role === 'web' ? 'web' : 'api') + '@sha256:' + 'a'.repeat(64)])),
}

test('VM 이력은 승인된 순서를 유지하고 이력이 없는 첫 설치를 구분한다', () => {
  const history = [record, { ...record, version: 'v0.1.49' }, record]
  assert.deepEqual(parseReleases(history), history)
  assert.deepEqual(parseReleases([]), [])
})
test('잘못된 버전 경로와 이미지, 확인 시각은 표시하지 않는다', () => {
  for (const change of [{ version: '../../invalid' }, { images: {} }, { confirmed_at: 'yesterday' },
    { images: { ...record.images, api: 'private.example/secret' } }, { source: '?' }]) {
    assert.throws(() => parseReleases([{ ...record, ...change }]))
  }
  assert.throws(() => parseReleases(Array(21).fill(record)))
})
