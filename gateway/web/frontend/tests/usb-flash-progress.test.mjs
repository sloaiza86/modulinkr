import test from 'node:test'
import assert from 'node:assert/strict'
import { flashPercentage } from '../src/lib/usb-flash-progress.ts'

test('el avance suma todas las partes sin reiniciarse en la segunda', () => {
  assert.equal(flashPercentage([100,900],0,100,100),10)
  assert.equal(flashPercentage([100,900],1,450,900),55)
  assert.equal(flashPercentage([100,900],1,900,900),100)
})
test('un recuento inválido no produce un porcentaje inventado', () => {
  assert.equal(flashPercentage([100],0,0,0),undefined)
  assert.equal(flashPercentage([100],-1,20,100),undefined)
  assert.equal(flashPercentage([100],0,Infinity,100),undefined)
})
