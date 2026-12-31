import { InfoIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InformationTip } from '@/components/information-tip'
import messages from '@/locales/messages.catalog.ts'

export function ControlDescription({ label, description, size = 'icon-xs' }: { label: string; description?: string; size?: 'icon-xs' | 'icon-sm' }) {
  if (!description?.trim()) return null
  return <span data-control-description className="inline-flex h-lh shrink-0 items-center align-top">
    <InformationTip
      label={messages.network.controlDescription.replace('{control}', label)}
      description={description}
      trigger={<Button type="button" variant="status" size={size} className="cursor-default text-muted-foreground pointer-coarse:cursor-pointer" />}
    ><InfoIcon aria-hidden="true" /></InformationTip>
  </span>
}
