import 'i18next'
import type en from './locales/en.json'

// Typed keys: a misspelled or missing English key fails `npm run build`.
declare module 'i18next' {
  interface CustomTypeOptions {
    resources: { translation: typeof en }
  }
}
