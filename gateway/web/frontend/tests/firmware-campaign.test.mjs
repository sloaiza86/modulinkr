import assert from 'node:assert/strict'
import test from 'node:test'
import { campaignStages, receivedPercent, canSelectCampaignNode, campaignNodeRoute, campaignNodeAvailability, filterCampaignNodes, toggleVisibleCampaignNodes, emptyCampaignNodeFilters, campaignReference, campaignTimezone, newCampaignDraft } from '../src/lib/firmware-campaign.ts'
import { notificationDestination } from '../src/lib/workspace-api.ts'

test('el borrador usa la zona de Configuración y su fecha local aunque el navegador esté en otro día', () => {
  const now = Date.parse('2026-11-24T02:30:00Z')
  assert.equal(campaignTimezone('auto', 'Europe/Madrid'), 'Europe/Madrid')
  assert.equal(campaignTimezone(undefined, 'Europe/Madrid'), null)
  assert.equal(campaignTimezone('Invalid/Timezone', 'Europe/Madrid'), null)
  const fixed = campaignTimezone('America/Bogota', 'Europe/Madrid')
  assert.equal(fixed, 'America/Bogota')
  const draft = newCampaignDraft(fixed, now)
  assert.equal(draft.timezone, 'America/Bogota')
  assert.equal(draft.start_date, '2026-11-23')
  assert.equal(draft.deadline_date, draft.start_date)
})

test('la recepción completa no confirma instalación ni arranque', () => {
  const target = {state:'verifying', received_fragments:100}
  assert.equal(receivedPercent(target,100),100)
  assert.deepEqual(campaignStages(target),['done','active','pending','pending'])
  assert.deepEqual(campaignStages({...target,state:'confirmed'}),['done','done','done','done'])
  assert.deepEqual(campaignStages({...target,state:'installing'}),['done','done','active','pending'])
})
test('la selección admite desconexión pero requiere identidad física sin conflicto', () => {
  assert.equal(canSelectCampaignNode({device_uid:'010203040506',online:false}),true)
  assert.equal(canSelectCampaignNode({device_uid:'000000000000'}),false)
  assert.equal(canSelectCampaignNode({device_uid:'010203040506',identity_blocked:'conflict'}),false)
})
test('el aviso lleva a la actualización concreta y rechaza identificadores ajenos al contrato', () => {
  assert.equal(notificationDestination('#/configuracion/nodo/firmware?campaign='+'a'.repeat(32)),'firmware:'+'a'.repeat(32))
  assert.equal(notificationDestination('#/configuracion/nodo/firmware?campaign=../../etc'),'system')
})

test('uses the full compilation identity and requires a current report before excluding a node', () => {
  const node={device_uid:'010203040506',fw_version:'0.0.94+aaaaaaaaaaaa',version_current:true}
  assert.equal(canSelectCampaignNode(node,'0.0.94+aaaaaaaaaaaa'),false)
  assert.equal(canSelectCampaignNode(node,'0.0.94+bbbbbbbbbbbb'),true)
  assert.equal(canSelectCampaignNode({...node,version_current:false},'0.0.94+aaaaaaaaaaaa'),true)
})
test('does not invent a failed phase when the node has not reported it', () => {
  assert.deepEqual(campaignStages({state:'failed'}),['pending','pending','pending','pending'])
  assert.deepEqual(campaignStages({state:'failed',last_phase:3}),['done','done','blocked','pending'])
})

const availableVersion = '0.0.94+aaaaaaaaaaaa'
const filterNodes = [
  {origin:1,device_uid:'000000000001',name:'Sensor exterior',fw_version:availableVersion,version_current:true,online:true,parent_id:255,hop_count:1},
  {origin:2,device_uid:'000000000002',name:'Sensor interior',fw_version:'0.0.94+bbbbbbbbbbbb',version_current:true,online:true,parent_id:1,hop_count:2},
  {origin:3,device_uid:'000000000003',name:'Supernodo',fw_version:'0.0.93+cccccccccccc',version_current:false,online:false,transport:'nbiot'},
  {origin:4,device_uid:'000000000004',name:'Conflicto',online:true,identity_blocked:true},
  {origin:5,name:'Sin identidad',online:false},
]

test('combines name or identity search with all three node filters', () => {
  const filters = {version:'0.0.94+bbbbbbbbbbbb',route:'lora_relay',availability:'transport_pending'}
  assert.deepEqual(filterCampaignNodes(filterNodes,'  SENSOR  ',filters,availableVersion).map(node=>node.origin),[2])
  assert.deepEqual(filterCampaignNodes(filterNodes,'000000000002',filters,availableVersion).map(node=>node.origin),[2])
  assert.deepEqual(filterCampaignNodes(filterNodes,'exterior',filters,availableVersion),[])
  assert.deepEqual(filterCampaignNodes(filterNodes,'', {...filters,version:availableVersion},availableVersion),[])
  assert.deepEqual(filterCampaignNodes(filterNodes,'', {...filters,version:'0.0.94'},availableVersion).map(node=>node.origin),[2])
})

test('keeps missing observations and blocked identities as distinct filter results', () => {
  assert.equal(campaignNodeRoute(filterNodes[3]),'unknown')
  assert.equal(campaignNodeAvailability(filterNodes[3],availableVersion),'identity_blocked')
  assert.equal(campaignNodeAvailability(filterNodes[2],availableVersion),'offline')
  assert.deepEqual(filterCampaignNodes(filterNodes,'',{...emptyCampaignNodeFilters,version:'unknown',availability:'identity_blocked'},availableVersion).map(node=>node.origin),[4,5])
  assert.deepEqual(filterCampaignNodes(filterNodes,'super',{...emptyCampaignNodeFilters,route:'nbiot'},availableVersion).map(node=>node.origin),[3])
})

test('availability follows the transport reported by the Gateway', () => {
  for (const index of [0,1,2]) {
    const node = {...filterNodes[index], online:true, version_current:false}
    assert.equal(campaignNodeAvailability({...node,transportAvailable:true},availableVersion),'online')
    assert.equal(campaignNodeAvailability({...node,transportAvailable:false},availableVersion),'transport_pending')
  }
})

test('network updates refuse older releases, including mixed selections and last known versions', () => {
  const newer = { ...filterNodes[0], fw_version: '0.0.100+bbbbbbbbbbbb' }
  const offline = { ...newer, version_current: false, online: false }
  for (const node of [newer, offline]) {
    assert.equal(canSelectCampaignNode(node, availableVersion), false)
    assert.equal(campaignNodeAvailability(node, availableVersion), 'newer_installed')
    assert.equal(canSelectCampaignNode(node, '0.1.0+aaaaaaaaaaaa'), true)
    assert.equal(canSelectCampaignNode(node, '0.0.100+aaaaaaaaaaaa'), true)
    const mixed = [node, ...filterNodes.slice(1)]
    assert.deepEqual(toggleVisibleCampaignNodes([], mixed, true, availableVersion), [filterNodes[1].device_uid, filterNodes[2].device_uid])
    assert.deepEqual(filterCampaignNodes(mixed, '', { ...emptyCampaignNodeFilters, availability: 'newer_installed' }, availableVersion), [node])
  }
})

test('only a current full compilation match is classified as installed', () => {
  assert.equal(campaignNodeAvailability(filterNodes[0],availableVersion),'installed')
  assert.equal(campaignNodeAvailability(filterNodes[1],availableVersion),'transport_pending')
  assert.equal(campaignNodeAvailability({...filterNodes[0],version_current:false},availableVersion),'online')
  const unknown = {...filterNodes[0],fw_version:undefined}
  assert.equal(campaignNodeAvailability(unknown),'online')
  assert.equal(canSelectCampaignNode(unknown),true)
})

test('selecting or clearing filtered nodes preserves hidden selections and eligibility', () => {
  const selected = ['000000000003']
  const visible = [filterNodes[0],filterNodes[1],filterNodes[3],filterNodes[4]]
  const checked = toggleVisibleCampaignNodes(selected,visible,true,availableVersion)
  assert.deepEqual(checked,['000000000003','000000000002'])
  assert.deepEqual(toggleVisibleCampaignNodes(checked,visible,true,availableVersion),checked)
  assert.deepEqual(toggleVisibleCampaignNodes(checked,visible,false,availableVersion),selected)
  assert.deepEqual(selected,['000000000003'])
})

test('clearing filter criteria preserves the name search', () => {
  assert.deepEqual(filterCampaignNodes(filterNodes,'sensor',{...emptyCampaignNodeFilters,route:'nbiot'},availableVersion),[])
  assert.deepEqual(filterCampaignNodes(filterNodes,'sensor',emptyCampaignNodeFilters,availableVersion).map(node=>node.origin),[1,2])
})

test('campaign references remain distinguishable when their first eight characters match', () => {
  const ids = ['aaaaaaaa0bbbbbbbbbbbbbbbbbbbbbbb','aaaaaaaa1ccccccccccccccccccccccc','dddddddd2eeeeeeeeeeeeeeeeeeeeeee']
  const campaigns = ids.map(campaign_id=>({campaign_id}))
  assert.equal(campaignReference(ids[0],campaigns),'aaaaaaaa0')
  assert.equal(campaignReference(ids[1],campaigns),'aaaaaaaa1')
  assert.equal(campaignReference(ids[2],campaigns),'dddddddd')
})
