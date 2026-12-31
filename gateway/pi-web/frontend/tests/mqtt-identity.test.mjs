import assert from 'node:assert/strict'
import test from 'node:test'
import {UsbConfig} from '../src/lib/usb-config.ts'
import {mqttIdentityRows} from '../src/lib/mqtt-identity.ts'

const uid='aaaaaaaaaaaa',deployment='112233445566',fingerprint='b'.repeat(64),nonce='c'.repeat(32)
const config={schema_version:'3.8',node:{id:7,type:'super_node',deployment_id:deployment},transport:{mqtt:{host:'broker.example.test',port:8883,tls:true,authentication:'client_certificate'}}}

test('USB requests a public CSR, displays distinct states and installs only the public bundle',async()=>{
  const session=new UsbConfig({}),sent=[],chunks=[],states=[],requests=[],progress=[]
  const bundle={request_id:nonce,device_uid:uid,deployment_id:deployment,fingerprint,purpose:'supernode_mqtt',certificate:'public-certificate',issuer_root:'public-root',expires_at:'2027-11-01T00:00:00Z',broker:{host:'broker.example.test',port:8883,server_ca:'public-ca'}}
  let installed=false,replies=0
  session.hello=async()=>({device_uid:uid,mqtt_identity_version:1,mqtt:installed?{device_uid:uid,state:'installed',fingerprint,expires_at:1825027200}: {state:'missing'}})
  session.send=async line=>sent.push(line)
  session.writer={write:async bytes=>{chunks.push([...bytes]);installed=true}}
  session.waitLine=async()=>[null,`CFG:MQTT.CSR ${nonce} ${btoa('-----BEGIN CERTIFICATE REQUEST-----\npublic-csr\n-----END CERTIFICATE REQUEST-----\n')}`,'CFG:READY','CFG:MQTT.OK'][++replies]
  const before=globalThis.fetch
  globalThis.fetch=async(path,options)=>{const body=JSON.parse(options.body);requests.push({path,body});return new Response(JSON.stringify(path.endsWith('/enrollments')?bundle:{state:'installed'}))}
  try{
    const result=await session.installMqtt(config,uid,value=>progress.push(value),value=>states.push(value.mqtt.state))
    assert.equal(result.mqtt.fingerprint,fingerprint)
    assert.deepEqual(states,['issued','installed'])
    assert.equal(sent[0],'CFG.MQTT.CSR');assert.match(sent[1],/^CFG.MQTT.PUT [0-9]+ [0-9a-f]{64}$/)
    const transmitted=Uint8Array.from(chunks.flat())
    assert.deepEqual(JSON.parse(new TextDecoder().decode(transmitted)),bundle)
    const checksum=[...new Uint8Array(await crypto.subtle.digest('SHA-256',transmitted))].map(x=>x.toString(16).padStart(2,'0')).join('')
    assert.equal(sent[1],`CFG.MQTT.PUT ${transmitted.length} ${checksum}`)
    assert.deepEqual(requests.map(x=>x.path),['/api/mqtt/devices/enrollments','/api/mqtt/devices/identity-installations'])
    assert.equal(JSON.stringify(requests).includes('PRIVATE KEY'),false)
    assert.equal(requests[1].body.state,'installed');assert.equal(progress.length,4)
  }finally{globalThis.fetch=before}
})

test('a revoked certificate requires recovery and never requests another serial with the same device key',async()=>{
  const session=new UsbConfig({})
  session.hello=async()=>({device_uid:uid,mqtt_identity_version:1,mqtt:{device_uid:uid,deployment_id:deployment,broker_host:config.transport.mqtt.host,broker_port:8883,fingerprint,expires_at:Date.now()/1000+365*86400,state:'installed'}})
  session.send=async()=>assert.fail('No debe emitir una CSR con una clave revocada')
  const before=globalThis.fetch;globalThis.fetch=async()=>new Response(JSON.stringify({state:'revoked'}))
  try{await assert.rejects(session.installMqtt(config,uid,()=>{}),/revocado/)}finally{globalThis.fetch=before}
})

test('expired or missing public metadata is rendered without credential fields',()=>{
  assert.equal(mqttIdentityRows({state:'connected',expires_at:1})[1][1],'Caducado')
  const rows=mqttIdentityRows({state:'missing'})
  assert.equal(rows[1][1],'Sin certificado');assert.equal(rows.length,3)
})

test('saving a supernode always runs provisioning even without an identity display callback',async()=>{
  const session=new UsbConfig({}),identity={device_uid:uid,schemas:'3.8',usb_config_status:1};let provisioned=0,replies=0,operation
  session.hello=async()=>identity;session.prepare=async()=>identity
  session.installMqtt=async()=>{provisioned++;return identity}
  session.send=async line=>{operation=line.split(' ').at(-1)};session.writer={write:async()=>{}}
  session.waitLine=async()=>++replies===1?`CFG:READY ${operation}`:`CFG:OK ${operation} saved`
  const before=globalThis.fetch;globalThis.fetch=async path=>new Response(JSON.stringify(path==='/api/identidad/configurar'?{config:JSON.stringify(config)}:{state:'recorded'}))
  try{await session.put(config,uid,()=>{});assert.equal(provisioned,1)}finally{globalThis.fetch=before}
})
