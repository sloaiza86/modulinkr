import { test } from 'node:test'
import assert from 'node:assert/strict'
import { alarmRuleName, draftFields, makeAlarmPreview, makeRule, MAX_ALARM_NAME_LENGTH } from '../src/review/alarms-model.ts'

const first = '001122334455'
const second = '554433221100'
const options = {
  nodes: [{device_uid: first}, {device_uid: second}],
  channels: [{device_uid: first, channel_id: 7}, {device_uid: second, channel_id: 9}],
  recipients: [{id: 'operator'}],
  components: ['gateway_radio'],
  resources: ['gateway_cpu', 'gateway_memory', 'gateway_storage', 'server_cpu', 'server_memory', 'server_storage'],
  certificates: ['viewer_https'],
}
const validDraft = {
  ...draftFields(null), name: ' Temperatura de sala ', device_uid: first, channel_id: '7',
  threshold: '-0.5', recipient_ids: ['operator'],
}

const namedOptions = {
  ...options,
  nodes: [{device_uid: first, origin: 1, name: 'Sala norte'}, {device_uid: second, origin: 2, name: ''}],
  channels: [{device_uid: first, channel_id: 7, name: 'Temperatura'},
    {device_uid: second, channel_id: 9, name: 'Humedad'}],
}

test('suggests a name from the selected condition and node and refines it with the reading', () => {
  const draft = draftFields(null)
  assert.equal(draft.enabled, true)
  assert.equal(draftFields({enabled: false}).enabled, false)
  assert.equal(alarmRuleName(draft, namedOptions), '')
  assert.equal(alarmRuleName({...draft, device_uid: first}, namedOptions), 'Lectura por encima del umbral en Sala norte')
  const reading = {...validDraft, name: draft.name}
  assert.equal(makeRule(reading, null, namedOptions).rule.name, 'Temperatura por encima del umbral en Sala norte')
  assert.equal(alarmRuleName({...reading, kind: 'measurement_low', device_uid: second, channel_id: '9'}, namedOptions),
    'Humedad por debajo del umbral en Nodo 2')
  assert.equal(alarmRuleName({...draft, kind: 'node_offline', device_uid: second}, namedOptions), 'Nodo 2 sin conexión')
  assert.equal(alarmRuleName({...draft, kind: 'gateway_offline'}, namedOptions), 'Gateway sin comunicación')
})

test('keeps a written or saved name when the condition or node changes', () => {
  const custom = {...validDraft, kind: 'node_offline', device_uid: second, name: 'Revisión de la sala'}
  const {rule} = makeRule(custom, null, namedOptions)
  assert.equal(rule.name, 'Revisión de la sala')
  const saved = {...rule, id: 'alarm-id', revision: 2}
  assert.equal(makeRule({...draftFields(saved), kind: 'modbus_failure', device_uid: first}, saved, namedOptions).rule.name,
    'Revisión de la sala')
  assert.equal(alarmRuleName({...custom, name: ''}, namedOptions), '')
})

test('keeps the condition and node readable when a reading has a very long label', () => {
  const draft = {...validDraft, name: null}
  const longReading = {...namedOptions.channels[0], name: 'Temperatura '.repeat(MAX_ALARM_NAME_LENGTH)}
  assert.equal(alarmRuleName(draft, {...namedOptions, channels: [longReading]}),
    'Lectura por encima del umbral en Sala norte')
})

test('serializes only the parameters belonging to the chosen alarm condition', () => {
  const loaded = makeRule({...validDraft, after_seconds: '300', component: 'gateway_radio'}, null, options)
  assert.deepEqual(loaded.rule, {
    revision: 0, name: 'Temperatura de sala', enabled: true, notify_recovery: false,
    condition: {kind: 'measurement_high', device_uid: first, channel_id: 7, threshold: -0.5, hysteresis: 0},
    pending_seconds: 0, recipient_ids: ['operator'],
  })
  const missing = makeRule({...validDraft, kind: 'measurement_missing', after_seconds: '300'}, null, options)
  assert.deepEqual(missing.rule.condition, {kind: 'measurement_missing', device_uid: first, channel_id: 7, after_seconds: 300})
})

test('configures equipment usage without sending stale reading fields and keeps the selected duration', () => {
  for (const component of options.resources) {
    const draft = {...validDraft, kind: 'resource_high', component, threshold: '80.5', hysteresis: '5',
      name: null, pending_seconds: '180', notify_recovery: true}
    const {rule} = makeRule(draft, null, options)
    assert.deepEqual(rule.condition, {kind: 'resource_high', component, threshold: 80.5, hysteresis: 5})
    assert.equal(rule.pending_seconds, 180)
    assert.equal(rule.notify_recovery, true)
    assert.match(rule.name, /del (Gateway|Servidor)$/)
    assert.deepEqual(makeAlarmPreview(draft, options).message.condition, rule.condition)
    const existing = {...rule, id: 'resource-id', revision: 3}
    assert.deepEqual(makeRule(draftFields(existing), existing, options).rule, existing)
  }
})

test('checks resource selection and validates percentage points against the configured threshold', () => {
  const draft = {...validDraft, kind: 'resource_high', component: 'gateway_cpu', threshold: '80', hysteresis: '5'}
  for (const [threshold, hysteresis] of [['-1', '0'], ['100', '0'], ['80', '80.1'], ['80', '-1']]) {
    assert.deepEqual(makeRule({...draft, threshold, hysteresis}, null, options), {error: 'invalidNumber'})
  }
  assert.equal(makeRule({...draft, threshold: '0', hysteresis: '0'}, null, options).rule.condition.threshold, 0)
  assert.deepEqual(makeAlarmPreview({...draft, component: 'gateway_radio'}, options), {error: 'invalidSelection'})
  assert.deepEqual(makeAlarmPreview({...draft, kind: 'infrastructure_failure'}, options), {error: 'invalidSelection'})
})

test('previews the current condition without recipients or saving the rule', () => {
  const draft = {...validDraft, recipient_ids: [], kind: 'measurement_low', notify_recovery: true}
  assert.deepEqual(makeAlarmPreview(draft, options), {message: {
    name: 'Temperatura de sala', notify_recovery: true,
    condition: {kind: 'measurement_low', device_uid: first, channel_id: 7, threshold: -0.5, hysteresis: 0},
  }})
  assert.deepEqual(makeAlarmPreview({...draft, threshold: ''}, options), {error: 'invalidNumber'})
  assert.deepEqual(makeAlarmPreview({...draft, channel_id: '9'}, options), {error: 'invalidSelection'})
  assert.deepEqual(makeRule(draft, null, options), {error: 'invalidRule'})
})

test('requires the reading to belong to the chosen node and supports firmware events for all nodes', () => {
  assert.deepEqual(makeRule({...validDraft, device_uid: second}, null, options), {error: 'invalidSelection'})
  assert.deepEqual(makeRule({...validDraft, kind: 'firmware_failure', device_uid: ''}, null, options).rule.condition, {kind: 'firmware_failure'})
})

test('allows disabling a rule when its reading or recipient is no longer selectable', () => {
  const {rule} = makeRule({...validDraft, enabled: true}, null, options)
  const existing = {...rule, id: 'alarm-id', revision: 4}
  const unavailable = {...options, nodes: [], channels: [], recipients: []}
  const draft = draftFields(existing)
  assert.deepEqual(makeRule(draft, existing, unavailable), {error: 'unavailableRecipientHelp'})
  assert.deepEqual(makeRule({...draft, enabled: false}, existing, unavailable).rule, {...existing, enabled: false})
  assert.deepEqual(makeRule({...draft, enabled: false, channel_id: '42'}, existing, unavailable), {error: 'invalidSelection'})
})
