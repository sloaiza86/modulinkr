import assert from 'node:assert/strict'
import test from 'node:test'
import { incidentReason, incidentSummary, incidentRetry, incidentCopy } from '../src/lib/firmware-incidents.ts'

const incident = {code:'node_no_response',retryable:true,resolved_at:null,resolution:null}

test('a missing reply describes the observation without inventing firmware incompatibility', () => {
  assert.equal(incidentSummary(incident),'El nodo no responde')
  assert.match(incidentReason(incident).detail,/causa no está confirmada/)
  assert.doesNotMatch(incidentReason(incident).detail,/incompatib|versión antigua/)
})

test('a recovered incident keeps its reason but no longer promises another retry', () => {
  const recovered = {...incident,resolved_at:1800000000,resolution:'recovered'}
  assert.match(incidentSummary(recovered),/^Incidencia anterior: El nodo no responde$/)
  assert.equal(incidentRetry(recovered,false),incidentCopy.retryRecovered)
  assert.equal(incidentRetry(recovered,true),incidentCopy.retryRecovered)
})

test('retry information distinguishes a live schedule from review and a closed update', () => {
  assert.equal(incidentRetry(incident,false),incidentCopy.retryAutomatic)
  assert.equal(incidentRetry({...incident,retryable:false},false),incidentCopy.retryReview)
  assert.equal(incidentRetry({...incident,resolution:'campaign_closed',resolved_at:1800000000},true),incidentCopy.retryClosed)
})

test('unknown diagnostics use an honest localized fallback', () => {
  const unknown = {...incident,code:'future_internal_error'}
  assert.match(incidentReason(unknown).title,/sin una causa confirmada/)
  assert.doesNotMatch(incidentSummary(unknown),/future_internal_error/)
})
