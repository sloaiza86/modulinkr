import assert from 'node:assert/strict'
import { createPrivateKey, createPublicKey } from 'node:crypto'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { languages } from '../src/lib/locale.ts'
import { generateDatabaseKey, latestMeasurements, publicKeyLine, saveDatabaseKey } from '../src/lib/database-access.ts'

test('the browser downloads PKCS#8 matching the OpenSSH public key and can retry before creation', async t => {
  const pair = await generateDatabaseKey()
  const link = { download: '', click() {} }
  globalThis.document = { createElement: tag => {
    assert.equal(tag, 'a')
    return link
  } }
  globalThis.window = { setTimeout: fn => fn() }
  t.after(() => {
    delete globalThis.document
    delete globalThis.window
  })
  let file
  t.mock.method(URL, 'createObjectURL', blob => {
    file = blob
    return 'blob:local'
  })
  const revoke = t.mock.method(URL, 'revokeObjectURL', () => {})
  await saveDatabaseKey(pair)
  const pem = await file.text()
  assert.match(link.download, /^modulinkr-db-[a-f0-9]{8}\.pem$/)
  assert.ok(pem.startsWith('-----BEGIN PRIVATE KEY-----\n'))
  assert.equal(publicKeyLine(pem), '')
  const key = createPrivateKey(pem)
  assert.equal(key.asymmetricKeyDetails.modulusLength, 3072)
  const publicKey = createPublicKey(key).export({format: 'jwk'})
  assert.equal(publicKeyLine(pair.publicKey), pair.publicKey)
  const data = Buffer.from(pair.publicKey.split(' ')[1], 'base64')
  let offset = 0
  function field() {
    const size = data.readUInt32BE(offset)
    offset += 4 + size
    return data.subarray(offset - size, offset)
  }
  assert.equal(field().toString(), 'ssh-rsa')
  assert.equal(field().toString('base64url'), publicKey.e)
  const modulus = field()
  assert.equal(modulus[0], 0)
  assert.equal(modulus.subarray(1).toString('base64url'), publicKey.n)
  assert.equal(offset, data.length)
  await saveDatabaseKey(pair)
  assert.ok(await file.text() === pem)
  assert.equal(revoke.mock.callCount(), 2)
  delete link.download
  await assert.rejects(saveDatabaseKey(pair), /download_unavailable/)
})

test('only the public key is sent, without comments, a second line or private key material', () => {
  const line = 'ssh-ed25519 ' + 'A'.repeat(68)
  assert.equal(publicKeyLine('  ' + line + ' example@local\n'), line)
  assert.equal(publicKeyLine(line + '\n' + line), '')
  assert.equal(publicKeyLine('ssh-rsa short'), '')
})

test('the query shown and copied in the viewer matches the connection guide', () => {
  const doc = readFileSync(new URL('../../../../server/query-access.md', import.meta.url), 'utf8')
  assert.ok(doc.includes('\n' + latestMeasurements + '\n'))
})

test('every locale explains PostgreSQL access through SSH independently of the client layout', () => {
  for (const locale of languages) {
    const file = new URL(`../src/locales/integrations.${locale}.json`, import.meta.url)
    const labels = JSON.parse(readFileSync(file, 'utf8'))
    const { connection, tunnel, verify, saveHelp, run } = labels.database
    assert.equal(Object.hasOwn(labels, 'scope'), false, locale)
    assert.match(connection, /PostgreSQL/, locale)
    assert.match(connection, /SSH/, locale)
    assert.ok(connection.includes('127.0.0.1:5432'), locale)
    assert.match(tunnel, /SSH/, locale)
    assert.match(verify, /SSH/, locale)
    assert.doesNotMatch([connection, tunnel, verify, saveHelp, run].join(' '), /\+/, locale)
  }
})
