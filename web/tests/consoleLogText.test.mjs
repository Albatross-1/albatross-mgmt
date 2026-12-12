import assert from 'node:assert/strict'
import test from 'node:test'
import { consoleLogText } from '../src/utils/consoleLogText.ts'

const id = 'd6983e64-d26a-4680-9904-390abc4511ec'
const revision = 'a'.repeat(64)
const oldLine = 'source_verified · source · succeeded · ' + id + ' · ' + revision

test('removes only the current run UUID and revision on old Ansible step rows', () => {
  assert.equal(consoleLogText({ tool: 'ansible', run_id: id, text: oldLine }), 'source_verified · source · succeeded')
  assert.equal(consoleLogText({ tool: 'ansible', run_id: 'other-id', text: oldLine }), oldLine)
  assert.equal(consoleLogText({ tool: 'terraform', run_id: id, text: oldLine }), oldLine)
})

test('preserves existing indentation and ordinary stdout and stderr text', () => {
  const text = '  TASK [verify] ***\n  failed: [node]'
  assert.equal(consoleLogText({ tool: 'ansible', run_id: id, text }), text)
})
