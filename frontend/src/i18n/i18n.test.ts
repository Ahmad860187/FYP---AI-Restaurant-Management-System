import { afterEach, describe, expect, it, vi } from 'vitest'
import i18next, { chooseLanguage, detectLanguage } from '.'
import ar from './locales/ar.json'
import en from './locales/en.json'
import fr from './locales/fr.json'

const PLURAL = /_(zero|one|two|few|many|other)$/

/** "order.viewOrder_one" and "order.viewOrder_other" are one text: "order.viewOrder". */
function texts(messages: object, prefix = ''): Set<string> {
  const keys = new Set<string>()
  for (const [key, value] of Object.entries(messages)) {
    if (typeof value === 'object') {
      for (const nested of texts(value, prefix + key + '.')) keys.add(nested)
    } else {
      keys.add(prefix + key.replace(PLURAL, ''))
    }
  }
  return keys
}

afterEach(async () => {
  vi.restoreAllMocks()
  window.localStorage.clear()
  await i18next.changeLanguage('en')
})

describe('interface languages', () => {
  it('has an Arabic and a French version of every English text', () => {
    const english = [...texts(en)]
    expect(english.filter((key) => !texts(ar).has(key))).toEqual([])
    expect(english.filter((key) => !texts(fr).has(key))).toEqual([])
    expect([...texts(ar)].filter((key) => !texts(en).has(key))).toEqual([])
    expect([...texts(fr)].filter((key) => !texts(en).has(key))).toEqual([])
  })

  it('uses the saved choice, then the browser language, then English', () => {
    const languages = vi.spyOn(navigator, 'languages', 'get')
    languages.mockReturnValue(['ar-LB', 'en'])
    expect(detectLanguage()).toBe('ar')
    languages.mockReturnValue(['de-DE', 'fr-CA'])
    expect(detectLanguage()).toBe('fr')
    languages.mockReturnValue(['de-DE'])
    expect(detectLanguage()).toBe('en')
    window.localStorage.setItem('mise.language', 'fr')
    languages.mockReturnValue(['ar-LB'])
    expect(detectLanguage()).toBe('fr')
  })

  it('lays Arabic out right to left and remembers the choice', async () => {
    await chooseLanguage('ar')
    expect(document.documentElement).toHaveAttribute('lang', 'ar')
    expect(document.documentElement).toHaveAttribute('dir', 'rtl')
    expect(window.localStorage.getItem('mise.language')).toBe('ar')
    expect(i18next.t('order.viewOrder', { count: 3 })).toBe(
      'عرض الطلب · 3 أصناف',
    )
    await chooseLanguage('fr')
    expect(document.documentElement).toHaveAttribute('dir', 'ltr')
  })

  it('falls back to English when a text has no translation', async () => {
    await i18next.changeLanguage('fr')
    i18next.removeResourceBundle('fr', 'translation')
    expect(i18next.t('menu.retry')).toBe('Retry menu')
    i18next.addResourceBundle('fr', 'translation', fr)
  })
})
