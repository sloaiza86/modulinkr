import test from 'node:test';
import assert from 'node:assert/strict';
import { serviceStatus, settingsReviewStates, previewServiceObservation } from '../src/review/settings-status.ts';

test('un informe caducado no confirma conexión, desconexión ni desactivación', () => {
  for (const kind of ['mqtt','database','wifi','ai','radio']) {
    assert.deepEqual(serviceStatus(kind,{current:false,configured:true,connected:true,enabled:false,credentialConfigured:true}),{label:'unknown',variant:'secondary'});
  }
});
test('la radio distingue conexión observada, desconexión, ausencia de observación y falta de puerto', () => {
  const observed = {current:true, configured:true};
  assert.deepEqual(serviceStatus('radio',{...observed, connected:true}),{label:'connected',variant:'success'});
  assert.deepEqual(serviceStatus('radio',{...observed, connected:false}),{label:'disconnected',variant:'destructive'});
  assert.equal(serviceStatus('radio',observed).label,'unknown');
  assert.equal(serviceStatus('radio',{...observed, configured:false, connected:false}).label,'unconfigured');
  assert.ok(!settingsReviewStates('radio').includes('disabled'));
});
test('MQTT distingue desconexión confirmada, estado desconocido y servicio desactivado', () => {
  const observed={current:true,configured:true,enabled:true};
  assert.equal(serviceStatus('mqtt',{...observed,connected:false}).label,'disconnected');
  assert.equal(serviceStatus('mqtt',{...observed,connected:null}).label,'unknown');
  assert.equal(serviceStatus('mqtt',{...observed,connected:false,enabled:false}).label,'disabled');
});
test('la configuración de IA no declara una conexión viva', () => {
  assert.equal(serviceStatus('ai',{current:true,configured:true,credentialConfigured:true,connected:false}).label,'configured');
  assert.equal(serviceStatus('ai',{current:true,configured:true,credentialConfigured:false}).label,'incomplete');
  assert.equal(serviceStatus('ai',{current:true,configured:true,credentialConfigured:true,connectionTested:false}).label,'incomplete');
  assert.equal(serviceStatus('ai',{current:true,configured:false,credentialConfigured:false}).label,'unconfigured');
});
test('base de datos conserva disponible, sin conexión y sin configurar como estados distintos', () => {
  assert.equal(serviceStatus('database',{current:true,configured:true,connected:true}).label,'available');
  assert.equal(serviceStatus('database',{current:true,configured:true,connected:false}).variant,'destructive');
  assert.equal(serviceStatus('database',{current:true,configured:false,connected:false}).label,'databaseUnconfigured');
});
test('solo Wi-Fi presenta conectando cuando se observa esa fase', () => {
  const observed={current:true,configured:true,connected:false,connecting:true};
  assert.equal(serviceStatus('wifi',observed).label,'connecting');
  assert.equal(serviceStatus('mqtt',observed).label,'disconnected');
  assert.ok(settingsReviewStates('wifi').includes('connecting'));
  assert.ok(!settingsReviewStates('mqtt').includes('connecting'));
  assert.ok(!settingsReviewStates('database').includes('disabled'));
  assert.ok(!settingsReviewStates('ai').includes('disconnected'));
});
test('los escenarios de muestra conservan la referencia guardada y no mutan el borrador', () => {
  const saved={configured:true,credentialConfigured:true};
  assert.equal(serviceStatus('ai',previewServiceObservation('incomplete',saved)).label,'incomplete');
  assert.equal(serviceStatus('mqtt',previewServiceObservation('stale',saved)).label,'unknown');
  assert.deepEqual(saved,{configured:true,credentialConfigured:true});
});
