// El centro del símbolo se mide en el plano del SVG completo de la marca.
export const symbol = { x: 128, y: 128, width: 1471, height: 256 }

export type Orientation = 'portrait' | 'landscape'
export const orientation = (width: number, height: number): Orientation => width >= height ? 'landscape' : 'portrait'
export const clamp = (x: number, low: number, high: number) => Math.max(low, Math.min(x, high))
export const mix = (a: number, b: number, u: number) => a + (b - a) * u

export function smooth(a: number, b: number, time: number) {
  const u = clamp((time - a) / (b - a), 0, 1)
  return u * u * (3 - 2 * u)
}

export function ease(a: number, b: number, time: number) {
  const u = clamp((time - a) / (b - a), 0, 1)
  return u * u * u * (10 + u * (6 * u - 15))
}

export function logoPoint(box: Pick<DOMRect, 'x' | 'y' | 'width' | 'height'>) {
  // HeaderBrand usa object-contain y object-left. Al estrecharse puede sobrar altura.
  const scale = Math.min(box.width / symbol.width, box.height / symbol.height)
  return { x: box.x + scale * symbol.x, y: box.y + box.height / 2 + scale * (symbol.y - symbol.height / 2), scale }
}

export function frameBounds(width: number, height: number, frame: { width: number; height: number }) {
  const vertical = frame.height > frame.width
  const scale = Math.min(Math.max(width / frame.width, height / frame.height),
    width / frame.width / (vertical ? 0.80 : 0.78), height / frame.height / (vertical ? 0.66 : 0.945))
  const w = frame.width * scale, h = frame.height * scale
  return { x: (width - w) / 2, y: (height - h) / 2, width: w, height: h, scale, vertical,
    borders: w < width - 0.5 || h < height - 0.5 }
}
