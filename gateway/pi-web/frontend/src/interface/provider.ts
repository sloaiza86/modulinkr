import { gatewayPost, gatewayRequest } from '@/lib/workspace-api'
import { providerOptions, type ProviderState } from '@/review/modbus-assistant-model'
import { useGatewayResource } from '@/hooks/use-gateway-resource'

type ProviderAccess = ProviderState & {can_configure: boolean}

const endpoint = '/api/ai/provider'

export async function readProfile(path: string, signal: AbortSignal) {
  const request = {signal: AbortSignal.any([signal, AbortSignal.timeout(20000)])}
  const me = await gatewayRequest<ProviderAccess>(path, request)
  const shared = me.can_configure ? await gatewayRequest<ProviderState>(endpoint, request) : me
  return {me, shared}
}

export function useProviderProfile() {
  return useGatewayResource(endpoint + '/me', 0, readProfile)
}

export function customUrl(state: ProviderState) {
  return state.provider === 'openai_compatible' ? state.base_url?.replace(/\/+$/, '') ?? '' : ''
}

export function saveProvider(provider: string, model: string, url: string, key: string, signal: AbortSignal) {
  const base_url = providerOptions.find(option => option.value === provider)?.endpoint ?? url
  return gatewayPost<ProviderState>(endpoint, {provider, model, base_url, api_key: key}, {}, signal)
}
