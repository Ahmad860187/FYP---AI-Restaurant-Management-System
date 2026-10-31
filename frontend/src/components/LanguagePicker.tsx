import { useTranslation } from 'react-i18next'
import { chooseLanguage, LANGUAGES } from '../i18n'
import type { Language } from '../i18n'

export function LanguagePicker() {
  const { t, i18n } = useTranslation()
  return (
    <label className="language-picker">
      <span className="sr-only">{t('app.language')}</span>
      <select
        value={i18n.resolvedLanguage ?? 'en'}
        onChange={(event) =>
          void chooseLanguage(event.target.value as Language)
        }
      >
        {LANGUAGES.map(({ code, label }) => (
          <option key={code} value={code} lang={code}>
            {label}
          </option>
        ))}
      </select>
    </label>
  )
}
