import assert from 'node:assert/strict'
import test from 'node:test'
import { firmwareVersionLabel, hideFirmwareBuildInLog, versionWithoutBuild } from '../src/lib/firmware-version.ts'

test('la presentación conserva solo los componentes numéricos sin alterar la identidad original', () => {
  const original = '0.0.90+bb631abc'
  assert.equal(firmwareVersionLabel(original), '0.0.90')
  assert.equal(original, '0.0.90+bb631abc')
  assert.equal(firmwareVersionLabel('1.2.3-rc.1+build.7'), '1.2.3')
  assert.equal(firmwareVersionLabel('1.2.3'), '1.2.3')
  for (const invalid of [null, '', 'desconocida', '0.0.90+', '0.0.90 texto', '1.2']) assert.equal(firmwareVersionLabel(invalid), null)
})

test('oculta el sufijo de compilación y conserva la versión preliminar', () => {
  assert.equal(versionWithoutBuild('0.0.144+6ec4d048693a'), '0.0.144')
  assert.equal(versionWithoutBuild('1.2.3-rc.1+build.7'), '1.2.3-rc.1')
  assert.equal(versionWithoutBuild('RUI_4.3.0_RAK3172-E'), 'RUI_4.3.0_RAK3172-E')
  assert.equal(hideFirmwareBuildInLog('from=0.0.144+6ec4d048693a to=v1.2.3-rc.1+build.7; count=+7.'),
    'from=0.0.144 to=v1.2.3-rc.1; count=+7.')
})
