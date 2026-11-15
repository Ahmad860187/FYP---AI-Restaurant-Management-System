import '@testing-library/jest-dom/vitest'
import { configure } from '@testing-library/react'
import '../i18n'

// The first test in each file also pays for jsdom and the first render. With every
// file running in parallel on a laptop that can pass 1 s, so waits get 5 s.
configure({ asyncUtilTimeout: 5000 })
