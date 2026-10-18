import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import App from './App'

describe('application foundation', () => {
  it('renders a visible starter page and backend health link', () => {
    render(<App />)

    expect(
      screen.getByRole('heading', {
        name: /restaurant system foundation is running/i,
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: /check backend health/i }),
    ).toHaveAttribute('href', 'http://localhost:8000/health')
  })
})
