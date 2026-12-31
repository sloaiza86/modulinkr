import test from 'node:test'
import assert from 'node:assert/strict'
import { layoutViolations, networkFrameViolations, toastActionViolations, toastActionMovement } from './layout-checks.mjs'

const report = overrides => ({viewportWidth:1280,viewportHeight:720,pageWidth:1280,pageHeight:720,legends:[],lists:[],footers:[],...overrides})

test('detects the measured legend defect from the bank review', () => {
  assert.deepEqual(layoutViolations(report({legends:[{iconCenter:630.609375,labelCenter:629}]})), ['legend_alignment:0'])
})

test('detects the long catalog overflowing the measured viewport', () => {
  assert.deepEqual(layoutViolations(report({pageHeight:839, lists:[{bottom:2273.5,footerTop:754.25}],footers:[{bottom:815.25}]})), ['page_vertical_overflow','list_footer_overlap:0','list_outside_viewport:0','footer_outside_viewport:0'])
})

test('accepts an internally scrollable list with a separate visible footer', () => {
  assert.deepEqual(layoutViolations(report({legends:[{iconCenter:630,labelCenter:630}],lists:[{bottom:620,footerTop:636,clientHeight:314,scrollHeight:1967}],footers:[{bottom:696}]})), [])
})

test('detects a history tooltip that has lost its values or centered date', () => {
  assert.deepEqual(layoutViolations(report({tooltips:[{center:200,labelCenter:185,measureCount:0}]})), ['tooltip_date_alignment:0','tooltip_measures_missing:0'])
})

test('detects the measured mismatch between topology and geographic frames', () => {
  const common = {heading:{x:256,y:20},intro:{x:256,y:89},frame:{x:256,y:133,width:1000,height:627}}
  assert.deepEqual(networkFrameViolations({...common,intro:{x:256,y:97}}, {...common,frame:{x:256,y:160.25,width:1000,height:535.75}}), ['intro_y','frame_y','frame_height'])
})

test('accepts shared network frames at the three measured window sizes', () => {
  for (const [x,y,width,height,headingX,headingY,introY] of [[256,133,1000,563,256,20,89],[256,169,620,507,256,20,89],[16,233,358,595,72,22,85]]) {
    const topology = {heading:{x:headingX,y:headingY,width:72},intro:{x,y:introY,height:20},frame:{x,y,width,height}}
    const map = {heading:{x:headingX,y:headingY,width:114},intro:{x,y:introY,height:width < 1000 ? 40 : 20},frame:{x,y,width,height}}
    assert.deepEqual(networkFrameViolations(topology, map), [])
  }
})

const toastReport = (actionTop, workspaceBottom, receivesPointer = true) => ({
  viewport: {width:900,height:700}, scroller: {rect:{bottom:workspaceBottom}},
  actions: [{name:'back', receivesPointer, rect:{left:554.765625,right:618.421875,top:actionTop,bottom:actionTop+32,width:63.65625,height:32}}],
  toasts: [{rect:{left:258,right:642,top:622,bottom:684}}],
})

test('detects the measured 900px toast intercepting the Back action', () => {
  assert.deepEqual(toastActionViolations(toastReport(627.75,700,false)), ['action_pointer_intercepted:0','toast_action_overlap:0'])
})

test('accepts the measured Back action above the reserved toast area', () => {
  assert.deepEqual(toastActionViolations(toastReport(533.75,606)), [])
})

test('detects the measured action movement when collapsing a toast stack', () => {
  assert.deepEqual(toastActionMovement(toastReport(289.75,362),toastReport(489.75,562)), ['action_moved:back'])
})

test('accepts a stable action while the complete toast stack expands or contracts', () => {
  assert.deepEqual(toastActionMovement(toastReport(289.75,362),toastReport(289.75,362)), [])
})

test('separa la etiqueta del título en la misma línea y al pasar debajo', () => {
  const cases = [
    { wrapped: false, gap: 0 }, { wrapped: true, gap: 0 },
    { wrapped: false, gap: 8 }, { wrapped: true, gap: 4 },
  ]
  assert.deepEqual(layoutViolations(report({ itemStatuses: cases })), ['item_status_gap:0', 'item_status_gap:1'])
})
