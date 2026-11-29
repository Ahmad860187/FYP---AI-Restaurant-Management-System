import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

type Schemas = components['schemas']
export type Suggestion = Schemas['DailySuggestion']
export type SuggestionDecision =
  Schemas['SuggestionDecisionRequest']['decision']
const path = tenantPath + '/insights/suggestions'

export function getDailySuggestions(signal: AbortSignal) {
  return staffRequest<Schemas['DailySuggestions']>(
    path,
    'GET',
    undefined,
    signal,
  )
}

export function decideSuggestion(
  id: string,
  decision: SuggestionDecision,
  reason: string,
  confirmedPrice: string | undefined,
  signal: AbortSignal,
) {
  const body: Schemas['SuggestionDecisionRequest'] = { decision }
  if (reason) body.reason = reason
  if (confirmedPrice !== undefined) body.confirmed_price = confirmedPrice
  return staffRequest<Schemas['SuggestionDecisionResult']>(
    path + '/' + encodeURIComponent(id) + '/decision',
    'POST',
    body,
    signal,
  )
}

export type OutcomeReport = Schemas['SuggestionOutcomes']
export type PriceEffect = Schemas['PriceChangeEffect']
export type EffectOrders = Schemas['PriceEffectOrders']

export function getSuggestionOutcomes(month: string, signal: AbortSignal) {
  const query = month ? '?' + new URLSearchParams({ month }) : ''
  return staffRequest<OutcomeReport>(
    path + '/outcomes' + query,
    'GET',
    undefined,
    signal,
  )
}

const effectPath = (approvalId: string) =>
  tenantPath +
  '/insights/price-changes/' +
  encodeURIComponent(approvalId) +
  '/effect'

export function getPriceEffect(approvalId: string, signal: AbortSignal) {
  return staffRequest<PriceEffect>(
    effectPath(approvalId),
    'GET',
    undefined,
    signal,
  )
}

export function getPriceEffectOrders(
  approvalId: string,
  window: 'before' | 'after',
  offset: number,
  signal: AbortSignal,
) {
  const query = new URLSearchParams({
    window,
    offset: String(offset),
    limit: '50',
  })
  return staffRequest<EffectOrders>(
    effectPath(approvalId) + '/orders?' + query,
    'GET',
    undefined,
    signal,
  )
}
