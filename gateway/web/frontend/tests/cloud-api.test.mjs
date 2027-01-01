import assert from 'node:assert/strict'
import test from 'node:test'
import { cloudErrorCode, cloudErrorMessage, cloudIdentityRows, cloudObservationCurrent, cloudCopy } from '../src/lib/cloud-errors.ts'
import { gatewayPost } from '../src/lib/workspace-api.ts'

test('el certificado del Gateway puede fallar sin caducar la sesión del navegador', async () => {
  const previousFetch=globalThis.fetch, previousWindow=globalThis.window
  let redirects=0
  globalThis.window={location:{assign:()=>redirects++}}
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:{code:'client_certificate_not_authorized'}}),{status:503})
  try {
    await assert.rejects(gatewayPost('/api/cloud/connection/test',{url:'https://api.example.test/api/v1'}),error=>error.status===503 && error.message===cloudCopy.errors.client_certificate_not_authorized)
    assert.equal(redirects,0)
  } finally { globalThis.fetch=previousFetch; if(previousWindow===undefined)delete globalThis.window;else globalThis.window=previousWindow }
})

test('los códigos de máquina se traducen y un código desconocido no llega a la UI',()=>{
  assert.equal(cloudErrorCode({error:{code:'api_unavailable'}}),'api_unavailable')
  assert.equal(cloudErrorCode({detail:{code:'api_client_certificate_expired'}}),'api_client_certificate_expired')
  assert.equal(cloudErrorMessage('unknown_internal_code'),cloudCopy.errors.fallback)
  const rows=cloudIdentityRows({device_uid:'010203040506',state:'invalid',code:'api_client_certificate_expired',expires_at:'invalid'})
  assert.equal(rows[0][1],'010203040506')
  assert.equal(rows[1][1],cloudCopy.states.unknown)
  assert.equal(rows.length,2)
  assert.equal(cloudErrorMessage('api_client_certificate_expired'),cloudCopy.errors.api_client_certificate_expired)
})

test('una observación de otra URL o anterior a 90 segundos no confirma la conexión actual',()=>{
  const configuration={configured:true,connection_id:'new-target'}
  assert.equal(cloudObservationCurrent(configuration,{target:'old-target',checked_at:100},110),false)
  assert.equal(cloudObservationCurrent(configuration,{target:'new-target',checked_at:100},191),false)
  assert.equal(cloudObservationCurrent(configuration,{target:'new-target',checked_at:100},99),false)
  assert.equal(cloudObservationCurrent(configuration,{target:'new-target',checked_at:100},190),true)
  assert.equal(cloudObservationCurrent({configured:false},{},110),true)
})
