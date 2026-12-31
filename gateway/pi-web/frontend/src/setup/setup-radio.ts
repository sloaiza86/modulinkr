export const radioRegions = {
  EU868: { min: 863000000, max: 870000000, frequency: 869525000, band: 'HF', base: 'A152-EU868' },
  US915: { min: 902000000, max: 928000000, frequency: 915000000, band: 'HF', base: 'A152-US915' },
  CN470: { min: 470000000, max: 510000000, frequency: 490000000, band: 'LF', base: 'A152-CN470' },
  AS923: { min: 920000000, max: 925000000, frequency: 923200000, band: 'HF', base: null },
} as const

export const radioLimits = { sf: [7, 12], network_id: [1, 254], max_ttl: [1, 15], tx_power_dbm: [2, 22] } as const
export const bandwidths = ['125', '250', '500'] as const
type Region = keyof typeof radioRegions
type Band = typeof radioRegions[Region]['band']
export type RadioDraft = {
  region: Region | ''
  band: Band | ''
  frequency_hz: string
  bw_khz: typeof bandwidths[number]
  confirmed: boolean
} & Record<keyof typeof radioLimits, string>

export function radioDefaults(region: RadioDraft['region']): RadioDraft {
  return {
    region, band: '', confirmed: false, frequency_hz: region ? String(radioRegions[region].frequency) : '',
    bw_khz: '125', sf: '7', network_id: '1', max_ttl: '4', tx_power_dbm: '10',
  }
}

export function frequencyRange(region: Region, bandwidth: RadioDraft['bw_khz']) {
  const { min, max } = radioRegions[region]
  const halfWidth = Number(bandwidth) * 500
  return [min + halfWidth, max - halfWidth] as const
}

export function radioSubmission(draft: RadioDraft) {
  const { region, band, confirmed, frequency_hz, bw_khz } = draft
  if (!region || !band || confirmed !== true) return { error: 'setup_radio_confirmation_required' } as const
  if (!Object.hasOwn(radioRegions, region) || !bandwidths.includes(bw_khz)) {
    return { error: 'setup_radio_profile_invalid' } as const
  }
  if (radioRegions[region].band !== band) return { error: 'setup_radio_band_mismatch' } as const
  const [min, max] = frequencyRange(region, bw_khz)
  if (!/^\d+$/.test(frequency_hz) || Number(frequency_hz) < min || Number(frequency_hz) > max) {
    return { error: 'setup_radio_channel_invalid', min, max } as const
  }
  for (const field of Object.keys(radioLimits) as (keyof typeof radioLimits)[]) {
    const [min, max] = radioLimits[field]
    const value = draft[field]
    if (!/^\d+$/.test(value) || Number(value) < min || Number(value) > max) {
      return { error: 'setup_radio_value_invalid', field, min, max } as const
    }
  }
  return { profile: {
    region, frequency_hz: Number(frequency_hz), sf: Number(draft.sf), bw_khz: Number(bw_khz),
    network_id: Number(draft.network_id), max_ttl: Number(draft.max_ttl),
    tx_power_dbm: Number(draft.tx_power_dbm), band, confirmed,
  } } as const
}

export type SetupRadioProfile = NonNullable<ReturnType<typeof radioSubmission>['profile']>
