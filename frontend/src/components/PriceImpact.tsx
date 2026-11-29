import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'

type Rise = components['schemas']['BriefPriceRise']

/** How much an ingredient rose and which dishes it hits (SCRUM-88).
 *
 * `compact` keeps the brief's one-line highlight to one phone screen: at most one dish
 * name and a count. The full list stays in the details and the evidence drawer.
 */
export function PriceImpact({
  rise,
  compact = false,
}: {
  rise: Rise
  compact?: boolean
}) {
  const { t } = useTranslation()
  const names = (rise.dishes ?? []).map((dish) => dish.name)
  const affected =
    names.length === 0
      ? t('brief.affectsNone')
      : compact && names.length > 1
        ? t('brief.affectsMore', { dish: names[0], count: names.length - 1 })
        : t('brief.affects', { dishes: names.join(', ') })
  return (
    <span className="brief-price-impact">
      {' · '}
      <bdi dir="ltr">
        {rise.rise_percent == null
          ? t('brief.riseFromZero')
          : t('brief.riseBy', { percent: rise.rise_percent })}
      </bdi>
      {' · '}
      {affected}
    </span>
  )
}
