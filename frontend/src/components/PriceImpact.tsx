import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'

type Rise = components['schemas']['BriefPriceRise']

/** How much an ingredient rose and which dishes it hits (SCRUM-88). */
export function PriceImpact({ rise }: { rise: Rise }) {
  const { t } = useTranslation()
  const dishes = rise.dishes.map((dish) => dish.name).join(', ')
  return (
    <span className="brief-price-impact">
      {' · '}
      <bdi dir="ltr">
        {rise.rise_percent === null
          ? t('brief.riseFromZero')
          : t('brief.riseBy', { percent: rise.rise_percent })}
      </bdi>
      {' · '}
      {dishes ? t('brief.affects', { dishes }) : t('brief.affectsNone')}
    </span>
  )
}
