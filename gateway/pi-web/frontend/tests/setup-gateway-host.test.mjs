import assert from 'node:assert/strict'
import test from 'node:test'
import { gatewayCertificateHost } from '../src/setup/setup-client.ts'

const address = '192.0.2.24'

test('an empty host keeps the installation IPv4 and never selects a DNS name implicitly', () => {
  assert.equal(gatewayCertificateHost('', address), '')
  assert.equal(gatewayCertificateHost('   ', address), '')
  assert.equal(gatewayCertificateHost('', 'gateway.example.org'), null)
  assert.equal(gatewayCertificateHost('', '::1'), null)
  assert.equal(gatewayCertificateHost(' 192.0.2.17 ', address), '192.0.2.17')
})

test('an explicit DNS name uses lowercase and bounded labels', () => {
  const maximum = [63, 63, 63, 61].map(n => 'a'.repeat(n)).join('.')
  for (const host of ['Gate-01.Plant.EXAMPLE', 'gw.local', '2.plant3', 'gw.2a', maximum]) {
    assert.equal(gatewayCertificateHost(' ' + host + ' ', address), host.toLowerCase(), host)
  }
  assert.equal(gatewayCertificateHost(maximum + 'a', address), null)
  assert.equal(gatewayCertificateHost('a'.repeat(64) + '.org', address), null)
})

test('invalid management IPv4 addresses cannot be selected as DNS names', () => {
  for (const host of ['0.0.0.0', '255.255.255.255', '169.254.1.1', '224.0.0.1', '239.0.0.1',
    '192.0.2.012', '192.0.2.999', '192.0.2', '127.1', '::1', '[2001:db8::1]']) {
    assert.equal(gatewayCertificateHost(host, address), null, host)
    assert.equal(gatewayCertificateHost('', host), null, host)
  }
})

test('a DNS name is a complete hostname without URL components or a trailing dot', () => {
  for (const host of ['gw', 'localhost', 'gw.LocalHost', 'gw.local.', 'gw..local', '.gw.local',
    'gw_.local', '-gw.local', 'gw-.local', 'gw.123', 'gw.0x', 'gw.0xff', 'gw.0Xa2', 'gw.abc-', 'ga te.local', 'gáte.local',
    'https://gw.local', 'gw.local:443', 'gw.local/path', 'gw.local?q', '*.local', 'user@gw.local']) {
    assert.equal(gatewayCertificateHost(host, address), null, host)
  }
})
