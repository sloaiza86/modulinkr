import assert from 'node:assert/strict'
import test from 'node:test'
import { elapsedAgo, approximateExecutionAgo } from '../src/lib/elapsed-time.ts'

const reference = +new Date('2026-10-20T12:00:00Z')
test('los tiempos crecen sin ceros y conservan como máximo dos unidades útiles', () => {
  for (const [seconds, expected] of [[0,'hace 0 s'],[45,'hace 45 s'],[728,'hace 12 min 8 s'],[6972,'hace 1 h 56 min'],[266400,'hace 3 días 2 h'],[604800,'hace 1 semana']]) {
    assert.equal(elapsedAgo(seconds, reference), expected)
  }
  assert.equal(elapsedAgo((reference - +new Date('2026-08-20T12:00:00Z')) / 1000, reference), 'hace 2 meses')
  assert.equal(elapsedAgo((reference - +new Date('2024-09-20T12:00:00Z')) / 1000, reference), 'hace 2 años 1 mes')
})
test('los meses son de calendario y los datos inválidos conservan ausencia', () => {
  const leap = +new Date('2024-03-01T12:00:00Z')
  assert.equal(elapsedAgo(29*86400, leap), 'hace 1 mes')
  for (const value of [undefined,NaN,Infinity,-1]) assert.equal(elapsedAgo(value, reference), null)
})

test('última ejecución usa solo minutos, horas o días sin saltar antes del límite', () => {
  for (const [seconds,expected] of [[0,'hace menos de 1 min'],[59,'hace menos de 1 min'],[60,'hace 1 min'],[3599,'hace 59 min'],[3600,'hace 1 h'],[7199,'hace 1 h'],[7200,'hace 2 h'],[86399,'hace 23 h'],[86400,'hace 1 día'],[604800,'hace 7 días']]) assert.equal(approximateExecutionAgo(seconds),expected)
  for (const seconds of [undefined,NaN,Infinity,-1]) assert.equal(approximateExecutionAgo(seconds),null)
})
