import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { requestMenuEarly } from '../api/restaurant'
import { connectionFetch, requireConnection } from '../connectivity'
import i18next from '../i18n'
import { Root } from '../Root'
import { tableFromRoute } from '../routing'

const mezze = 'mezze-id'
const drinks = 'drinks-id'
const menu = {
  restaurant_id: 'c8fc168c-b516-5055-8a32-7ab06d0332f6',
  currency: 'USD',
  categories: [
    {
      id: mezze,
      name: 'Mezze',
      sort_order: 0,
      translations: { ar: { name: 'مازة' } },
    },
    { id: drinks, name: 'Drinks', sort_order: 1 },
  ],
  items: [
    {
      id: 'hummus-id',
      category_id: mezze,
      sort_order: 0,
      name: 'Hummus & warm pita',
      description: 'Chickpeas',
      price: { amount: '6.50', currency: 'USD' },
      available: true,
      allergens: ['Sesame'],
      translations: { ar: { name: 'حمص مع خبز دافئ', description: null } },
    },
    {
      id: 'lemonade-id',
      category_id: drinks,
      sort_order: 0,
      name: 'Mint lemonade',
      description: 'Fresh mint',
      price: { amount: '4.50', currency: 'USD' },
      available: false,
      allergens: [],
    },
  ],
}

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn(
    async () =>
      new Response(JSON.stringify(menu), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
  )
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(async () => {
  cleanup()
  vi.unstubAllGlobals()
  window.location.hash = ''
  window.localStorage.clear()
  await i18next.changeLanguage('en')
})

describe('guest table menu (SCRUM-54)', () => {
  it('reads the table from a QR link and ignores every other route', () => {
    expect(tableFromRoute('/table/T7')).toBe('T7')
    expect(tableFromRoute('/table/Terrace%202')).toBe('Terrace 2')
    expect(tableFromRoute('/table/%E0%A4%A')).toBe('%E0%A4%A')
    expect(tableFromRoute('/table/' + 'x'.repeat(40))).toHaveLength(20)
    expect(tableFromRoute('/table/')).toBe('')
    // Invisible and bidi characters never reach the order (as for allergy labels).
    expect(tableFromRoute('/table/T%E2%80%8F7%E2%80%8B')).toBe('T7')
    expect(tableFromRoute('/table/%E2%80%8B%E2%80%8E')).toBe('')
    // Counted in characters, as the server does: an emoji is one.
    expect(
      Array.from(tableFromRoute('/table/' + '😀'.repeat(25))!),
    ).toHaveLength(20)
    expect(tableFromRoute('/menu')).toBeNull()
    expect(tableFromRoute('/table/T7/extra')).toBeNull()
  })

  it('refreshes draft prices when the menu regains focus', async () => {
    window.location.hash = '/table/T7'
    render(<Root />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    const [first, ...rest] = menu.items
    fetchMock.mockImplementation(async () =>
      new Response(
        JSON.stringify({
          ...menu,
          items: [
            { ...first, price: { ...first.price, amount: '8.25' } },
            ...rest,
          ],
        }),
      ),
    )
    fireEvent(window, new Event('focus'))
    const cart = screen.getByRole('button', { name: /view order/i })
    expect(
      (await screen.findAllByText('USD 8.25', { exact: false })).length,
    ).toBeGreaterThan(0)
    expect(cart).toHaveTextContent(/8\.25/)
  })

  it('opens the menu from a table link with no sign-in or staff tools', async () => {
    window.location.hash = '/table/T7'
    render(<Root />)
    expect(
      await screen.findByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Our menu' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Table T7')).toBeInTheDocument()
    expect(screen.getByText('USD 6.50', { exact: false })).toBeInTheDocument()
    expect(screen.getByText('Sold out')).toBeInTheDocument()
    // Guests can add what is available (SCRUM-55), with no staff tools or sign-in.
    expect(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    ).toBeEnabled()
    expect(
      screen.queryByRole('button', { name: 'Add Mint lemonade' }),
    ).toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(screen.queryByLabelText(/password/i)).toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('uses the menu request started before the first render instead of a second one', async () => {
    window.location.hash = '/table/T7'
    requestMenuEarly()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    render(<Root />)
    expect(
      await screen.findByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it("shows the phone's language where a translation exists, else the original", async () => {
    await i18next.changeLanguage('ar')
    window.location.hash = '/table/T7'
    render(<Root />)
    expect(
      await screen.findByRole('heading', { name: 'حمص مع خبز دافئ' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'قائمتنا' })).toBeInTheDocument()
    expect(screen.getByText('الطاولة T7')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'مازة' })).toBeInTheDocument()
    // No translation: the original name and category stay.
    expect(
      screen.getByRole('heading', { name: 'Mint lemonade' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drinks' })).toBeInTheDocument()
  })

  it('filters by category and by the original dish name', async () => {
    window.location.hash = '/table/T7'
    render(<Root />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(screen.getByRole('button', { name: 'Drinks' }))
    expect(
      screen.queryByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'All dishes' }))
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'hummus' },
    })
    expect(
      screen.getByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Mint lemonade' })).toBeNull()
  })

  it('tells a guest what an outage means for them, not for staff', async () => {
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    expect(requireConnection).toThrow()
    window.location.hash = '/table/T7'
    render(<Root />)
    const banner = screen.getByRole('complementary', {
      name: 'Connection status',
    })
    expect(banner).toHaveTextContent(
      'The menu may be out of date until the connection returns. To order, ask your server.',
    )
    expect(banner).not.toHaveTextContent('saved on this device')
    // Back online: a fresh API response clears the banner for the next test.
    online.mockRestore()
    await act(async () => {
      await connectionFetch('/api/test')
    })
    expect(
      screen.queryByRole('complementary', { name: 'Connection status' }),
    ).toBeNull()
  })
})
