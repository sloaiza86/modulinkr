export async function modbusPickerLayout(tab) {
  return tab.playwright.locator('[role="dialog"]:has(#picker-fill)').evaluate(dialog => {
    const body = dialog.querySelector('[data-picker-body]')
    const bounds = dialog.getBoundingClientRect()
    const positions = Object.fromEntries([...dialog.querySelectorAll('#picker-node,#picker-device,#picker-op,#picker-item,#picker-value,#picker-fill')].map(control => {
      const field = control.closest('[data-slot=field]') ?? control
      const { x, y, width, height } = field.getBoundingClientRect()
      return [control.id, { x, y, width, height }]
    }))
    return {
      width: innerWidth, height: innerHeight, positions, scrollTop: body.scrollTop,
      dialogOverflow: dialog.scrollWidth - dialog.clientWidth, bodyOverflow: body.scrollWidth - body.clientWidth,
      pageOverflow: document.documentElement.scrollWidth - innerWidth,
      top: bounds.top, bottom: bounds.bottom, left: bounds.left, right: bounds.right,
      bodyBottom: body.getBoundingClientRect().bottom,
    }
  })
}

export function assertModbusPickerLayout(layout, tolerance = 1) {
  const { top, bottom, left, right, width, height, positions } = layout
  if (top < -tolerance || left < -tolerance || right > width + tolerance || bottom > height + tolerance) {
    throw new Error('Modbus picker is outside the viewport')
  }
  if (Math.max(layout.dialogOverflow, layout.bodyOverflow, layout.pageOverflow) > tolerance) {
    throw new Error('Horizontal overflow in Modbus picker')
  }
  const fill = positions['picker-fill']
  if (fill.y + fill.height > bottom + tolerance || fill.y < layout.bodyBottom - tolerance) {
    throw new Error('Modbus picker actions overlap the scrolling area')
  }
  const node = positions['picker-node'], device = positions['picker-device']
  if (device && width >= 640 && (Math.abs(node.y - device.y) > tolerance || Math.abs(node.width - device.width) > tolerance)) {
    throw new Error('Destination columns are misaligned')
  }
  if (device && width < 640 && (node.y + node.height > device.y || Math.abs(node.x - device.x) > tolerance)) {
    throw new Error('Destination fields are not stacked on mobile')
  }
  return { passed: true }
}
