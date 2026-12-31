import assert from 'node:assert/strict'

function checkPercentage(text, locale) {
  const number = text.replace(/[\s%]/g, '')
  const gap = locale === 'en' ? '' : locale === 'oc-aranes' ? '\u202f' : '\u00a0'
  assert.match(number, /^\d+([.,]\d+)?$/)
  assert.equal(text, locale === 'eu' ? '%' + gap + number : number + gap + '%')
  return Number(number.replace(',', '.'))
}

export async function checkEquipmentTrend(card) {
  const locale = await card.evaluate(element => element.ownerDocument.documentElement.lang)
  const plot = card.locator('.plot.story')
  const labels = await plot.locator('svg text').filter({ hasText: '%' }).allTextContents()
  const ticks = labels.map(text => checkPercentage(text, locale))
  assert.ok(ticks.length >= 2)
  const detail = await plot.locator('.cursor strong:visible').textContent()
  const value = checkPercentage(detail, locale)
  assert.ok(value >= 0 && value <= 100)
  return { ticks, value }
}

export async function checkEquipmentHistory(dialog, metric, period, coverage) {
  const title = await dialog.getByRole('heading').first().innerText()
  const selected = dialog.locator('button[aria-pressed=true]')
  assert.equal(await selected.getAttribute('aria-label'), period)
  assert.equal(title, `${metric} · ${period}`)
  if (!coverage) {
    assert.equal(await dialog.getByRole('slider').getAttribute('aria-label'), title)
    return { title }
  }
  const chart = dialog.getByRole('application')
  assert.equal(await chart.getAttribute('aria-label'), title)
  const locale = await chart.evaluate(element => element.ownerDocument.documentElement.lang)
  const labels = (await chart.locator('text').allTextContents()).filter(text => text.includes('%'))
  const ticks = labels.map(text => checkPercentage(text, locale))
  assert.ok(ticks.length >= 2)
  assert.ok(ticks.every(value => value >= 0 && value <= 100), JSON.stringify(ticks))
  assert.equal(new Set(ticks).size, ticks.length)
  return { title, ticks }
}
