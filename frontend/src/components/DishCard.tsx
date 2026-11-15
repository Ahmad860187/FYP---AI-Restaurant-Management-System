import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { formatList, money } from '../domain/menu'
import type { MenuItem } from '../domain/menu'
import { FoodArt } from './FoodArt'
import { Icon } from './Icon'

/** One dish on the menu. `action` is the staff add button; guests read only. */
export function DishCard({
  item,
  action,
}: {
  item: MenuItem
  action?: ReactNode
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  return (
    <article className={'menu-card' + (!item.available ? ' unavailable' : '')}>
      <div className={'dish-art ' + item.accent}>
        {item.art ? (
          <FoodArt kind={item.art} />
        ) : (
          <Icon name="menu" size={38} />
        )}
        {!item.available && (
          <span className="sold-out">{t('menu.soldOut')}</span>
        )}
      </div>
      <div className="dish-content">
        <span className="dish-category">{item.category}</span>
        <h3>{item.name}</h3>
        <p>{item.description}</p>
        <span className="allergen-line">
          {item.allergens.length
            ? t('menu.contains', {
                list: formatList(item.allergens, language),
              })
            : t('menu.noAllergens')}
        </span>
        <div className="dish-footer">
          <strong>{money(item.price, language)}</strong>
          {action}
        </div>
      </div>
    </article>
  )
}
