import { toast } from '@/components/ui/toast-manager'
import { connectContext } from '../context.js'
import { LirkiMark } from './controls.jsx'
import { EquipmentIcon } from './overview.jsx'
import { Application } from '../workspace.jsx'
connectContext({
  LirkiMark,
  Glyph43: EquipmentIcon,
  toast,
})
export { Application }
