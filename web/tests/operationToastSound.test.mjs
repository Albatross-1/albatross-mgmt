import assert from 'node:assert/strict'
import { test } from 'node:test'
import { playOperationToastSound } from '../src/shared/operationToastSound.ts'

function played(status) {
  const tones = []
  const context = {
    currentTime: 4,
    destination: {},
    createOscillator() {
      const tone = { gain: [] }
      tones.push(tone)
      return {
        frequency: { setValueAtTime: (value) => { tone.frequency = value } },
        connect(gain) { return gain },
        disconnect() { tone.oscillatorDisconnected = true },
        start(time) { tone.start = time },
        stop(time) { tone.end = time; this.onended() },
      }
    },
    createGain() {
      const tone = tones.at(-1)
      const save = (value, time) => tone.gain.push({ value, time })
      return {
        gain: { setValueAtTime: save, linearRampToValueAtTime: save, exponentialRampToValueAtTime: save },
        connect(destination) { tone.destination = destination },
        disconnect() { tone.gainDisconnected = true },
      }
    },
  }
  playOperationToastSound(context, status)
  for (const tone of tones) assert.equal(tone.destination, context.destination)
  return tones
}

test('receipt, completion and failure sound distinct and end in under 300ms', () => {
  const receipt = played('pending')
  const completion = played('success')
  const failure = played('error')
  assert.equal(receipt.length, 1)
  assert.equal(completion.length, 2)
  assert.equal(failure.length, 2)
  assert.ok(completion[0].frequency < completion[1].frequency)
  assert.ok(failure[0].frequency > failure[1].frequency)
  for (const pattern of [receipt, completion, failure]) {
    assert.ok(pattern.at(-1).end - pattern[0].start < .3)
    for (const tone of pattern) {
      assert.ok(tone.gain[1].value <= .09)
      assert.equal(tone.gain[0].value, tone.gain.at(-1).value)
      assert.ok(tone.oscillatorDisconnected && tone.gainDisconnected)
    }
  }
})
