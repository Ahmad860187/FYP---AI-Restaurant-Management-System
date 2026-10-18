import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import App from './App'

beforeEach(() => {
  window.location.hash = '/menu'
})
afterEach(cleanup)
describe('menu and order workspace', () => {
  it('filters by category and search and recovers from an empty result', () => {
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Drinks' }))
    expect(
      screen.getByRole('heading', { name: 'Mint lemonade' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Grilled halloumi' }),
    ).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'no such dish' },
    })
    expect(screen.getByText('No dishes found')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /show all dishes/i }))
    expect(
      screen.getByRole('heading', { name: 'Grilled halloumi' }),
    ).toBeInTheDocument()
  })
  it('combines additions, calculates subtotal and removes the final quantity', () => {
    render(<App />)
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    expect(order.getByRole('button', { name: /review order/i })).toBeDisabled()
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('2')
    expect(order.getAllByText('$13.00').length).toBeGreaterThan(0)
    expect(order.getByRole('button', { name: /review order/i })).toBeEnabled()
    fireEvent.click(
      order.getByRole('button', { name: 'Decrease Hummus & warm pita' }),
    )
    fireEvent.click(
      order.getByRole('button', { name: 'Decrease Hummus & warm pita' }),
    )
    expect(order.getByText('A good meal starts here.')).toBeInTheDocument()
    expect(order.getByRole('button', { name: /review order/i })).toBeDisabled()
  })
  it('prevents unavailable items and supports takeaway without a table', () => {
    render(<App />)
    expect(
      screen.getByRole('button', { name: 'Add Pistachio cloud' }),
    ).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Takeaway' }))
    expect(
      screen.queryByRole('combobox', { name: 'Table' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('Takeaway order')).toBeInTheDocument()
  })
  it('renders the kitchen placeholder on a direct route', () => {
    window.location.hash = '/kitchen'
    render(<App />)
    expect(
      screen.getByRole('heading', { name: 'Your kitchen, in sync.' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /review order/i }),
    ).not.toBeInTheDocument()
  })
  it('recovers from an unknown route instead of showing fake page content', () => {
    window.location.hash = '/missing'
    render(<App />)
    expect(
      screen.getByRole('link', { name: /back to the menu/i }),
    ).toHaveAttribute('href', '#/menu')
  })
})
