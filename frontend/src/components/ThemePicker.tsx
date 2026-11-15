import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { chooseTheme, savedTheme } from '../theme'
import type { Theme } from '../theme'

export function ThemePicker() {
  const { t } = useTranslation()
  const [theme, setTheme] = useState(savedTheme)
  return (
    <label className="theme-picker">
      <span className="sr-only">{t('theme.label')}</span>
      <select
        value={theme}
        onChange={(event) => {
          const value = event.target.value as Theme
          chooseTheme(value)
          setTheme(value)
        }}
      >
        <option value="system">{t('theme.system')}</option>
        <option value="light">{t('theme.light')}</option>
        <option value="dark">{t('theme.dark')}</option>
      </select>
    </label>
  )
}
