import master from '@/assets/welcome/Q0.svg?raw'
import signature from '@/assets/t1-light.svg'
import signatureDark from '@/assets/t1-dark.svg'

export function brandLogo(dark: boolean) {
  return dark ? signatureDark : signature
}

// Las marcas académicas se muestran sobre blanco incluso con el tema oscuro.
export const brandSymbol = 'data:image/svg+xml;charset=utf-8,' +
  encodeURIComponent(master.replaceAll('#FAF9F5', '#0A171D'))
