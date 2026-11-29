import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import i18n from '../i18n'
import { MenuConfigurationWorkspace } from './MenuConfigurationWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
}))
vi.mock('../api/staff', () => ({ ...api, tenantPath: '/restaurants/test' }))

const endpoint = '/restaurants/test/menu/configuration'
const catalog = (version: number, name: string) => ({
  currency: 'USD',
  dishes: [],
  ingredients: [],
  modifiers: [],
  recipes: [
    {
      id: 'sauce',
      version,
      name,
      menu_item_id: null,
      yield_quantity: '1',
      yield_unit: 'g',
      is_complete: false,
      components: [],
      unit_cost: '0.00',
      allergens: [],
      allergens_complete: false,
    },
  ],
})

afterEach(cleanup)

test('reloads the current recipe after a stale save and resubmits its new version', async () => {
  await i18n.changeLanguage('en')
  api.restoreSession.mockResolvedValue(undefined)
  api.staffRequest
    .mockResolvedValueOnce(catalog(1, 'Sauce'))
    .mockRejectedValueOnce(
      new ApiFailure(409, 'configuration_changed', 'Stale'),
    )
    .mockResolvedValueOnce(catalog(2, 'Updated sauce'))
    .mockResolvedValueOnce(catalog(3, 'Final sauce'))
  render(<MenuConfigurationWorkspace />)

  fireEvent.change(await screen.findByLabelText('Choose a recipe'), {
    target: { value: 'sauce' },
  })
  fireEvent.change(screen.getByLabelText('Name'), {
    target: { value: 'Draft' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'This entry changed. Reload before editing it again.',
  )
  expect(api.staffRequest).toHaveBeenNthCalledWith(
    2,
    endpoint + '/recipes/sauce',
    'PUT',
    expect.objectContaining({ version: 1, name: 'Draft' }),
  )

  fireEvent.click(screen.getByRole('button', { name: 'Reload' }))
  await waitFor(() =>
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue(
      'Updated sauce',
    ),
  )
  fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), {
    target: { value: 'Final sauce' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(await screen.findByText('Changes saved.')).toBeVisible()
  expect(api.staffRequest).toHaveBeenNthCalledWith(
    4,
    endpoint + '/recipes/sauce',
    'PUT',
    expect.objectContaining({ version: 2, name: 'Final sauce' }),
  )
})
