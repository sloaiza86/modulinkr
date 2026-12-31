import test from 'node:test'
import assert from 'node:assert/strict'
import { buildGuided, calculateCrc, crc16, decodeResponse, formatHex, parseHex, rawInteger, RawValidationError, validateFrame } from '../src/lib/modbus-raw.ts'

const frame = bytes => [...bytes, crc16(bytes) & 255, crc16(bytes) >>> 8]
test('builds the standard register request with CRC low byte first', () => {
  assert.equal(formatHex(buildGuided(1, 3, '0', '2', '')), '01 03 00 00 00 02 C4 0B')
  assert.deepEqual(buildGuided(1, 3, '0x0', '0x2', ''), buildGuided(1, 3, '0', '2', ''))
})
test('packs multiple coils least significant bit first', () => {
  const bytes = buildGuided(7, 15, '0', '9', '1 0 1 1 0 0 0 1 1')
  assert.deepEqual(bytes.slice(4, -2), [0, 9, 2, 141, 1])
})
test('packs multiple registers as raw words without changing their order', () => {
  assert.deepEqual(buildGuided(1, 16, '20', '2', '0x1234, 65535').slice(4, -2), [0, 2, 4, 18, 52, 255, 255])
})
test('enforces function-specific quantities, address boundaries and slave identity', () => {
  for (const operation of [() => buildGuided(1, 3, '65535', '2', ''), () => buildGuided(1, 3, '0', '126', ''), () => buildGuided(1, 16, '0', '2', '1'), () => buildGuided(0, 3, '0', '1', '')]) assert.throws(operation)
  assert.throws(() => validateFrame(buildGuided(1, 3, '0', '1', ''), 2), /invalid_slave/)
})
test('identifies the invalid guided field and its recoverable range', () => {
  const cases = [
    [() => rawInteger('0', 247, 'slave', 1), 'slave', 1, 247],
    [() => buildGuided(1, 3, '-1', '2', ''), 'address', 0, 65535],
    [() => buildGuided(1, 3, '65535', '2', ''), 'address', 0, 65534],
    [() => buildGuided(1, 1, '0', '2001', ''), 'count', 1, 2000],
    [() => buildGuided(1, 3, '0', '126', ''), 'count', 1, 125],
    [() => buildGuided(1, 15, '0', '1969', ''), 'count', 1, 1968],
    [() => buildGuided(1, 16, '0', '124', ''), 'count', 1, 123],
    [() => buildGuided(1, 5, '0', '1', '2'), 'values', 0, 1],
    [() => buildGuided(1, 6, '0', '1', '65536'), 'values', 0, 65535],
  ]
  for (const [operation, field, minimum, maximum] of cases) {
    assert.throws(operation, error => error instanceof RawValidationError && error.field === field && error.limits.minimum === minimum && error.limits.maximum === maximum)
  }
})
test('reports the expected number of values for a multiple write', () => {
  assert.throws(() => buildGuided(1, 16, '0', '2', '1'), error => error instanceof RawValidationError && error.field === 'values' && error.limits.expected === 2)
  assert.equal(validateFrame(buildGuided(1, 16, '0', '2', '1 2'), 1).modifying, true)
})
test('CRC calculation appends a missing CRC and replaces an invalid known CRC explicitly', () => {
  assert.equal(calculateCrc('01 03 00 00 00 02'), '01 03 00 00 00 02 C4 0B')
  assert.equal(calculateCrc('01 03 00 00 00 02 00 00'), '01 03 00 00 00 02 C4 0B')
  assert.equal(calculateCrc('01 03 00 00 00 02 C4 0B'), '01 03 00 00 00 02 C4 0B')
})
test('rejects malformed hex and never sends a bad CRC', () => {
  for (const value of ['0', 'GG', '01-03', '01 0x03']) assert.throws(() => parseHex(value))
  assert.throws(() => validateFrame(parseHex('01 03 00 00 00 02 00 00'), 1), /invalid_crc/)
})
test('accepts a full 256-byte custom frame and treats it as modifying', () => {
  const bytes = frame([1, 65, ...Array(252).fill(0)])
  assert.equal(bytes.length, 256)
  assert.deepEqual(validateFrame(bytes, 1), { modifying: true })
  assert.throws(() => parseHex('00'.repeat(257)), /invalid_length/)
})
test('decodes registers, exceptions and coils without engineering units', () => {
  const request = buildGuided(1, 3, '0', '2', '')
  assert.deepEqual(decodeResponse(request, frame([1, 3, 4, 0, 123, 1, 200])), { kind: 'registers', values: [123, 456] })
  assert.deepEqual(decodeResponse(request, frame([1, 131, 2])), { kind: 'exception', exception: 2 })
  assert.deepEqual(decodeResponse(buildGuided(1, 1, '0', '3', ''), frame([1, 1, 1, 5])), { kind: 'bits', values: [1, 0, 1] })
})
test('a valid CRC does not turn a mismatched or incomplete response into success', () => {
  const request = buildGuided(1, 3, '0', '2', '')
  assert.equal(decodeResponse(request, frame([2, 3, 4, 0, 1, 0, 2])).kind, 'invalid_response')
  assert.equal(decodeResponse(request, frame([1, 3, 2, 0, 1])).kind, 'invalid_response')
  assert.equal(decodeResponse(buildGuided(1, 6, '0', '1', '7'), frame([1, 6, 0, 0, 0, 8])).kind, 'invalid_response')
})
