import { createElement, type SVGProps } from 'react'

// Se conservan el orden y los trazados del Q0 de la entrega V52.
const segments = [
  ['3', 'currentColor', 'M16 110 L16 79 C16 65 19 54 25 45 L80 100 L80 156 L62 156 C55.33 156 49.67 153.67 45 149 L23 127 C18.33 122.33 16 116.67 16 110 Z'],
  ['0', '#FBBD01', 'M110 16 L79 16 C65 16 54 19 45 25 L100 80 L156 80 L156 62 C156 55.33 153.67 49.67 149 45 L127 23 C122.33 18.33 116.67 16 110 16 Z'],
  ['1', 'currentColor', 'M240 146 L240 177 C240 191 237 202 231 211 L176 156 L176 100 L194 100 C200.67 100 206.33 102.33 211 107 L233 129 C237.67 133.67 240 139.33 240 146 Z'],
  ['2', 'currentColor', 'M146 240 L177 240 C191 240 202 237 211 231 L156 176 L100 176 L100 194 C100 200.67 102.33 206.33 107 211 L129 233 C133.67 237.67 139.33 240 146 240 Z'],
] as const

export function LoadingSymbol({ monochrome, ...props }: SVGProps<SVGSVGElement> & { monochrome?: boolean } = {}) {
  return createElement('svg', {
    className: 'setup-symbol', viewBox: '0 0 256 256', width: 256, height: 256,
    focusable: false, 'aria-hidden': true, ...props,
  }, segments.map(([segment, fill, d]) => createElement('path', {
    key: segment, 'data-segment': segment, fill: monochrome ? 'currentColor' : fill, fillRule: 'evenodd', d,
  })))
}
