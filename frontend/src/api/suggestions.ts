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
