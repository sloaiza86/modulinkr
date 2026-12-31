// Comprueba el recorrido de una ficha abierta sin crear ni cambiar de navegador.
export async function checkNodeDetailContract(tab) {
  const report = { states: [], checks: [], readingClick: null }
  const verify = (condition, name, details = null) => {
    report.checks.push({ name, passed: Boolean(condition), details })
  }
  const snapshot = async () => {
    await tab.playwright.domSnapshot()
    return tab.playwright.evaluate(() => {
      const visible = (element) => {
        if (!element || element.closest('[hidden], [aria-hidden="true"]')) return false
        const style = getComputedStyle(element)
        return style.display !== 'none' && style.visibility !== 'hidden' && element.getClientRects().length > 0
      }
      const box = (element) => {
        if (!element) return null
        const rect = element.getBoundingClientRect()
        return {
          x: rect.x, y: rect.y, width: rect.width, height: rect.height,
          clientWidth: element.clientWidth, clientHeight: element.clientHeight,
          scrollWidth: element.scrollWidth, scrollHeight: element.scrollHeight,
        }
      }
      const dialogs = [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].filter(visible)
      const root = [...document.querySelectorAll('[data-node-detail]')].find(visible)
      if (!root) return { found: false, visibleDialogs: dialogs.length }
      const readings = root.querySelector('.node-detail-readings')
      const rows = [...(readings?.querySelectorAll('.node-detail-reading') ?? [])]
      const firstRow = rows[0]
      const firstName = firstRow?.querySelector('h4')
      const firstValue = firstRow?.querySelector('[data-slot="item-content"] > p')
      const chart = firstRow?.querySelector('svg.recharts-surface')
      const summary = root.querySelector('.node-detail-summary')
      const typography = (cell) => cell ? {
        text: cell.textContent?.trim(),
        fontWeight: getComputedStyle(cell).fontWeight,
        fontSize: getComputedStyle(cell).fontSize,
      } : null
      const health = [...root.querySelectorAll('h1, h2, h3, h4, h5, h6')]
        .find((heading) => heading.textContent?.trim() === 'Arranque y recuperación')
      const healthGroup = health?.closest('section')
      const footer = root.querySelector('[data-slot="dialog-footer"]')
      const disclosure = '[data-slot^="accordion"], details, [aria-expanded]'
      return {
        found: true,
        viewport: { width: innerWidth, height: innerHeight },
        selectedTab: root.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim(),
        visibleDialogs: dialogs.length,
        dialog: box(root),
        header: box(root.querySelector('[data-slot="dialog-header"]')),
        tabs: box(root.querySelector('[role="tablist"]')),
        body: box(root.querySelector('[data-node-detail-scroll]')),
        footer: box(footer),
        footerHasMoreData: [...(footer?.querySelectorAll('button, a, [role="button"]') ?? [])]
          .some((action) => action.textContent?.trim() === 'Ver más datos'),
        readings: {
          visible: visible(readings),
          rows: rows.length,
          interactiveElements: readings?.querySelectorAll('button, a, [role="button"], [data-slot="dialog-trigger"], [aria-haspopup="dialog"]').length ?? 0,
          firstName: typography(firstName),
          firstValue: typography(firstValue),
          chart: box(chart),
          layout: rows.map((row) => ({
            row: box(row),
            information: box(row.querySelector('[data-slot="item-content"]')),
            chart: box(row.querySelector('.node-detail-spark')),
          })),
        },
        summary: {
          readings: box(readings),
          controls: box(root.querySelector('.node-detail-controls')),
          divider: box(root.querySelector('.node-detail-summary-divider')),
          columnGap: summary ? Number.parseFloat(getComputedStyle(summary).columnGap) : null,
          rowGap: summary ? Number.parseFloat(getComputedStyle(summary).rowGap) : null,
        },
        health: {
          headingVisible: visible(health),
          disclosureAncestor: Boolean(health?.closest(disclosure)),
          disclosureInGroup: Boolean(healthGroup?.querySelector(disclosure)),
        },
        diagnosticGroups: [...root.querySelectorAll('.node-diagnostic-properties')].map((group) => ({
          maximumColumns: Number(group.dataset.columns),
          columns: getComputedStyle(group).gridTemplateColumns.split(/\s+/).length,
          columnGap: Number.parseFloat(getComputedStyle(group).columnGap),
          rowGap: Number.parseFloat(getComputedStyle(group).rowGap),
          overflow: group.scrollWidth > group.clientWidth + 1,
        })),
      }
    })
  }
  const selectTab = async (name) => {
    await tab.playwright.getByRole('tab', { name, exact: true }).click()
    return snapshot()
  }
  const checkState = (state, expectedTab, reference) => {
    report.states.push(state)
    verify(state.found, `${expectedTab}: ficha presente`)
    verify(state.selectedTab === expectedTab, `${expectedTab}: pestaña seleccionada`, state.selectedTab)
    verify(state.visibleDialogs === 1, `${expectedTab}: un único diálogo visible`, state.visibleDialogs)
    verify(Boolean(state.header && state.tabs && state.body && state.footer), `${expectedTab}: regiones de composición presentes`)
    verify(state.body && state.body.scrollWidth <= state.body.clientWidth + 1,
      `${expectedTab}: cuerpo sin desbordamiento horizontal`, state.body)
    verify(!state.footerHasMoreData, `${expectedTab}: pie sin Ver más datos`)
    if (reference) {
      for (const region of ['dialog', 'header', 'tabs', 'body', 'footer']) {
        const differences = Object.fromEntries(['x', 'y', 'width', 'height'].map((key) => [
          key, state[region] && reference[region] ? Math.abs(state[region][key] - reference[region][key]) : null,
        ]))
        verify(Object.values(differences).every((value) => value !== null && value <= 1),
          `${expectedTab}: geometría estable de ${region} con tolerancia de 1 px`, differences)
      }
    }
  }

  const initial = await snapshot()
  if (!initial.found) throw new Error('Se necesita una ficha de nodo abierta antes de ejecutar el contrato.')

  let failure = null
  let summary = null
  try {
    summary = await selectTab('Resumen')
    checkState(summary, 'Resumen')
    verify(summary.readings.visible, 'Resumen: lista de lecturas visible')
    verify(summary.readings.rows > 0, 'Resumen: muestra con al menos una lectura', summary.readings.rows)
    verify(summary.readings.interactiveElements === 0,
      'Resumen: lecturas sin botones, enlaces ni disparadores de diálogo', summary.readings.interactiveElements)
    verify(Boolean(summary.readings.chart?.width), 'Resumen: minigráfica de la muestra cargada')
    const desktop = summary.dialog.clientWidth > 620
    const narrow = summary.dialog.clientWidth <= 340
    const chartWidth = desktop ? 152 : narrow ? 112 : 136
    if (summary.readings.chart) {
      verify(summary.readings.chart.width <= chartWidth + 1 && summary.readings.chart.height <= 33,
        `Resumen: minigráfica compacta, máximo ${chartWidth} por 32 px con tolerancia de 1 px`, summary.readings.chart)
    }
    for (const [index, reading] of summary.readings.layout.entries()) {
      const gap = reading.information && reading.chart
        ? reading.chart.x - reading.information.x - reading.information.width : null
      const centerDifference = reading.information && reading.chart
        ? Math.abs(reading.chart.y + reading.chart.height / 2 - reading.information.y - reading.information.height / 2) : null
      verify(gap !== null && Math.abs(gap - (desktop ? 16 : 12)) <= 1
        && centerDifference !== null && centerDifference <= 1,
      `Resumen: lectura ${index + 1} agrupa información y tendencia en la misma fila`, { gap, centerDifference })
    }
    const { readings, controls, divider, columnGap, rowGap } = summary.summary
    verify(Boolean(readings && controls && divider), 'Resumen: lecturas, controles y separación presentes')
    if (readings && controls && divider) {
      if (desktop) {
        verify(Math.abs(readings.y - controls.y) <= 1 && controls.x > readings.x
          && Math.abs(columnGap - 24) <= 1
          && Math.abs(divider.x - readings.x - readings.width - 24) <= 1
          && Math.abs(controls.x - divider.x - divider.width - 24) <= 1,
        'Resumen: lecturas y controles en paralelo, con 24 px a cada lado del separador', summary.summary)
      } else {
        verify(Math.abs(readings.x - controls.x) <= 1 && controls.y > readings.y
          && Math.abs(rowGap - 24) <= 1
          && Math.abs(divider.y - readings.y - readings.height - 24) <= 1
          && Math.abs(controls.y - divider.y - divider.height - 24) <= 1,
        'Resumen: lecturas y controles apilados, con 24 px a cada lado del separador', summary.summary)
      }
    }
    if (summary.readings.firstName?.text) {
      await tab.playwright.getByRole('dialog').getByRole('heading', { name: summary.readings.firstName.text, exact: true }).click()
      report.readingClick = await snapshot()
      verify(report.readingClick.found && report.readingClick.visibleDialogs === 1
        && report.readingClick.selectedTab === 'Resumen',
      'Resumen: pulsar una lectura no abre otra capa', report.readingClick.visibleDialogs)
    }
    const activity = await selectTab('Actividad')
    checkState(activity, 'Actividad', summary)
    const diagnostics = await selectTab('Diagnóstico')
    checkState(diagnostics, 'Diagnóstico', summary)
    verify(diagnostics.health.headingVisible, 'Diagnóstico: información del dispositivo presente sin apertura adicional')
    verify(!diagnostics.health.disclosureAncestor && !diagnostics.health.disclosureInGroup,
      'Diagnóstico: información del dispositivo sin Accordion', diagnostics.health)
    verify(diagnostics.diagnosticGroups.length >= 3, 'Diagnóstico: grupos de propiedades presentes')
    for (const [index, group] of diagnostics.diagnosticGroups.entries()) {
      const expectedColumns = desktop ? group.maximumColumns : narrow ? 1 : 2
      verify(group.columns === expectedColumns && !group.overflow
        && Math.abs(group.columnGap - 24) <= 1 && Math.abs(group.rowGap - 16) <= 1,
      `Diagnóstico: grupo ${index + 1} usa ${expectedColumns} columnas sin desbordamiento`, group)
    }
  } catch (error) {
    failure = error
  } finally {
    try {
      const restored = await selectTab('Resumen')
      checkState(restored, 'Resumen', summary)
    } catch (error) {
      failure ??= error
    }
  }

  report.passed = !failure && report.checks.every((check) => check.passed)
  if (!report.passed) {
    const failed = report.checks.filter((check) => !check.passed).map((check) => check.name)
    const error = new Error(failure?.message ?? `Contrato de ficha incumplido: ${failed.join('; ')}`)
    error.report = report
    throw error
  }
  return report
}
