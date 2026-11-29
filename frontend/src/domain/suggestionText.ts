import type { TFunction } from 'i18next'
import type { Suggestion } from '../api/suggestions'

export function suggestionTitle(suggestion: Suggestion, t: TFunction) {
  if (!suggestion.title_key) return suggestion.title
  const params = suggestion.title_params ?? {}
  const part = params.part
  const localizedPart =
    typeof part === 'string'
      ? t('suggestions.dayparts.' + part, { defaultValue: part })
      : part
  return t('suggestions.titles.' + suggestion.title_key, {
    ...params,
    part: localizedPart,
    defaultValue: suggestion.title,
  })
}
