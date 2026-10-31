import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'
import ar from './locales/ar.json'
import en from './locales/en.json'
import fr from './locales/fr.json'

// SCRUM-116 (US-049): English, Arabic (right to left) and French. ADR-0001 chose i18next.
export const LANGUAGES = [
  { code: 'en', label: 'English' },
  { code: 'ar', label: 'العربية' },
  { code: 'fr', label: 'Français' },
] as const
export type Language = (typeof LANGUAGES)[number]['code']

const STORAGE_KEY = 'mise.language'

function isLanguage(value: unknown): value is Language {
  return LANGUAGES.some((language) => language.code === value)
}

/** The guest's own choice, else the first browser language we support, else English. */
export function detectLanguage(): Language {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY)
    if (isLanguage(saved)) return saved
  } catch {
    // Storage can be blocked (private browsing); fall back to the browser languages.
  }
  const preferred = navigator.languages?.length
    ? navigator.languages
    : [navigator.language]
  for (const tag of preferred) {
    const base = tag?.toLowerCase().split('-')[0]
    if (isLanguage(base)) return base
  }
  return 'en'
}

/** Switches language and remembers it, so a phone in Arabic can still choose French. */
export function chooseLanguage(language: Language): Promise<unknown> {
  try {
    window.localStorage.setItem(STORAGE_KEY, language)
  } catch {
    // Not remembered when storage is blocked; the choice still applies now.
  }
  return i18next.changeLanguage(language)
}

function applyToDocument(language: string) {
  document.documentElement.lang = language
  document.documentElement.dir = i18next.dir(language)
}

i18next.on('languageChanged', applyToDocument)

void i18next.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    ar: { translation: ar },
    fr: { translation: fr },
  },
  lng: detectLanguage(),
  // A missing translation shows the English text, never an empty label.
  fallbackLng: 'en',
  // React already escapes interpolated values such as dish names.
  interpolation: { escapeValue: false },
  initAsync: false,
})
applyToDocument(i18next.language)

export default i18next
