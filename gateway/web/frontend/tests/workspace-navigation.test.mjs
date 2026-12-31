import test from 'node:test'
import assert from 'node:assert/strict'
import { channelVisualizationUrl, visualizationInitialPeriod } from '../src/lib/workspace-navigation.ts'
import { equipmentChannel, equipmentPercentDomain, trendPoints } from '../src/lib/equipment-history.ts'
import { catalogMeasures } from '../src/lib/workspace-api.ts'

test('el histórico del popup conserva canal y límites sin arrastrar otro nodo', () => {
  const period = { preset: 'now-7d', start: 1000, end: 604801000 }
  const url = channelVisualizationUrl(81, period, 'https://gateway.local:8443/?screen=overview&node=23&panel=notifications')
  assert.equal(url.origin, 'https://gateway.local:8443')
  assert.equal(url.searchParams.get('screen'), 'visualization')
  assert.equal(url.searchParams.get('channel'), '81')
  assert.equal(url.searchParams.has('node'), false)
  assert.equal(url.searchParams.has('panel'), false)
  assert.deepEqual(visualizationInitialPeriod(url.search, 99), period)
})
test('una dirección temporal inválida conserva el periodo inicial seguro', () => {
  const reference = 100000000
  for (const search of ['', '?start=x&end=10', '?start=20&end=10', '?start=5']) {
    const period = visualizationInitialPeriod(search, reference)
    assert.equal(period.preset, 'now-24h')
    assert.equal(period.end, reference)
  }
  assert.throws(() => channelVisualizationUrl(0, {preset:'now-1h',start:1,end:2}, 'https://gateway.local/'))
})

test('los históricos del Gateway y del Servidor conservan canal y periodo sin seleccionar un nodo ajeno', () => {
  for (let channel = -1; channel >= -14; channel--) {
    const period={preset:'now-30d',start:1000,end:200000000}
    const url=channelVisualizationUrl(channel,period,'https://gateway.local/?node=7&section=radio')
    assert.equal(url.searchParams.get('channel'),String(channel))
    assert.equal(url.searchParams.has('node'),false)
    assert.deepEqual(visualizationInitialPeriod(url.search,999),period)
  }
  assert.throws(()=>channelVisualizationUrl(-15,{preset:'now-1h',start:1,end:2},'https://gateway.local/'))
})

test('cada indicador abre la serie de su equipo, incluso cuando comparte nombre', () => {
  const measures = ['cpu', 'memory', 'storage', 'availability', 'coverage']
  assert.deepEqual(measures.map(id => equipmentChannel('gateway', id)), [-5, -6, -7, -8, -12])
  assert.deepEqual(measures.map(id => equipmentChannel('server', id)), [-9, -10, -11, -13, -14])
  assert.equal(equipmentChannel('gateway', 'online'), -4)
  assert.equal(equipmentChannel('gateway', 'dutyCycle'), -1)
  assert.equal(equipmentChannel('server', 'online'), null)
  assert.equal(equipmentChannel('server', 'dutyCycle'), null)
  const options = catalogMeasures(['gateway', 'server'].map((host, index) => ({
    node_id: index ? 0 : 255, name: host,
    channels: measures.map(id => ({channel_id: equipmentChannel(host, id), name: '', read_id: id, unit: '%'})),
  })))
  assert.equal(options.length, 10)
  assert.ok(options.every(option => option.name))
  assert.deepEqual(options.filter(option => option.origin === 0).map(option => option.channel), [-9, -10, -11, -13, -14])
})

test('la curva usa el instante histórico de cada muestra y conserva las lagunas', () => {
  const end = 86400000
  assert.deepEqual(trendPoints([{timestamp: 0, value: 10}, {timestamp: end / 2, value: null}, {timestamp: end, value: 0}], end),
    [{hour: -24, value: 10}, {hour: -12, value: null}, {hour: 0, value: 0}])
})

test('el eje de porcentajes conserva el detalle al llegar a los límites', () => {
  assert.deepEqual(equipmentPercentDomain([0, 100]), [0, 100])
  assert.deepEqual(equipmentPercentDomain([100, 100]), [99.9, 100])
  assert.deepEqual(equipmentPercentDomain([0, 0]), [0, 0.1])
})
