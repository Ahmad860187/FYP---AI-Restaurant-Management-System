import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { AskAnswer } from '../api/insights'
import { ApiFailure } from '../api/restaurant'
import { ConnectionRequired } from '../connectivity'
import i18next from '../i18n'
import { AskWorkspace } from './AskWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
}))
vi.mock('../api/staff', () => ({
  restoreSession: api.restoreSession,
  staffRequest: api.staffRequest,
  tenantPath: '/restaurants/test',
}))

let permissions = ['reports.read']
let reply: () => Promise<AskAnswer>
let evidenceReply: (path: string) => Promise<unknown>

const unavailable: AskAnswer = {
  status: 'unavailable',
  text: 'The assistant is not available right now.',
  worded_by: 'server',
  language: 'en',
  unavailable_reason: 'disabled',
}
const answered: AskAnswer = {
  status: 'answered',
  text: 'Net sales last week were 1234.50 USD from 42 orders.',
  worded_by: 'model',
  language: 'en',
  basis:
    'Mise Demo, last week (Mon 9 Nov 2026 to Sun 15 Nov 2026), all channels.',
  result: {
    metric: 'sales_summary',
    status: 'ok',
    unavailable: null,
    interpretation: {
      restaurant_id: 'r1',
      restaurant_name: 'Mise Demo',
      timezone: 'Asia/Beirut',
      period: {
        start_date: '2026-11-09',
        end_date: '2026-11-15',
        starts_at: '2026-11-09T02:00:00Z',
        ends_at: '2026-11-16T02:00:00Z',
        description: 'last week = Mon 9 Nov 2026 to Sun 15 Nov 2026',
      },
      filters: { channel: 'dine_in' },
      defaults_applied: [],
      notes: ['Today is still in progress.'],
    },
    rows: [
      {
        label: 'USD',
        key: 'USD',
        measures: [
          { name: 'orders', value: '42', unit: 'orders' },
          { name: 'net_sales', value: '1234.50', unit: 'USD' },
        ],
      },
    ],
    evidence: {
      tables: ['orders'],
      record_kind: 'order',
      record_count: 42,
      record_ids: [],
      ids_truncated: false,
      recompute: {},
    },
  },
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = ['reports.read']
  reply = () => Promise.resolve(unavailable)
  evidenceReply = () => Promise.reject(new Error('Unexpected evidence request'))
  HTMLDialogElement.prototype.showModal = vi.fn(function (
    this: HTMLDialogElement,
  ) {
    this.setAttribute('open', '')
  })
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.removeAttribute('open')
  })
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockImplementation((path: string) => {
    if (path.endsWith('/staff/access'))
      return Promise.resolve({ owner: true, permissions })
    if (path.endsWith('/insights/suggestions'))
      return Promise.resolve({
        business_date: '2026-11-24',
        timezone: 'Asia/Beirut',
        can_decide: true,
        suggestions: [],
      })
    if (path.includes('/insights/evidence?')) return evidenceReply(path)
    return reply()
  })
})
afterEach(async () => {
  cleanup()
  await i18next.changeLanguage('en')
})

async function ask(question: string) {
  render(<AskWorkspace />)
  fireEvent.change(await screen.findByLabelText('Your question'), {
    target: { value: question },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

test('sends only the question to the ask endpoint and explains a disabled assistant', async () => {
  await ask('  How much did we sell last week?  ')
  expect(
    await screen.findByText(
      'The assistant is switched off for this restaurant. Your reports are not affected.',
    ),
  ).toBeVisible()
  expect(
    screen.getByRole('heading', {
      name: 'The assistant cannot answer right now',
    }),
  ).toBeVisible()
  expect(screen.getByText(unavailable.text)).toBeVisible()
  const suggestions = await screen.findByRole('region', {
    name: 'Daily suggestions',
  })
  expect(
    await within(suggestions).findByText(
      'No suggestions for this business day.',
    ),
  ).toBeVisible()
  expect(api.staffRequest).toHaveBeenCalledWith(
    '/restaurants/test/insights/ask',
    'POST',
    { question: 'How much did we sell last week?' },
    expect.any(AbortSignal),
    {},
    25_000,
  )
})

test('shows the answer as sent, what it covers and its figures', async () => {
  reply = () => Promise.resolve(answered)
  await ask('How much did we sell last week?')
  expect(await screen.findByText(answered.text)).toHaveAttribute('lang', 'en')
  expect(screen.getByText(answered.basis!)).toBeVisible()
  expect(screen.getByText('Mise Demo')).toBeVisible()
  expect(
    screen.getByText('last week = Mon 9 Nov 2026 to Sun 15 Nov 2026'),
  ).toBeVisible()
  expect(screen.getByText('channel: dine_in')).toBeVisible()
  expect(screen.getByText('Today is still in progress.')).toBeVisible()
  const figures = screen.getByRole('table', { name: 'Figures' })
  expect(figures).toHaveTextContent('Net sales 1234.50 USD')
  expect(figures).toHaveTextContent('Orders 42 orders')
  expect(
    screen.queryByRole('button', { name: /View evidence/ }),
  ).not.toBeInTheDocument()
  expect(
    screen.getByText(
      'Worded by the assistant. Every figure comes from your records.',
    ),
  ).toBeVisible()
})

test('opens and pages the selected sales contributor records for both fixed periods', async () => {
  const contributor = {
    label: 'Takeaway',
    key: 'channel:takeaway:USD',
    measures: [{ name: 'change', value: '-34.10', unit: 'USD' }],
  }
  const recompute = {
    metric: 'sales_change',
    period: { start_date: '2026-11-09', end_date: '2026-11-15' },
    compare_to: { start_date: '2026-11-02', end_date: '2026-11-08' },
  }
  const original = answered.result!
  reply = () =>
    Promise.resolve({
      ...answered,
      result: {
        ...original,
        metric: recompute.metric,
        rows: [
          { ...contributor, label: 'Net sales', key: 'total:USD' },
          contributor,
        ],
        evidence: { ...original.evidence, recompute },
      },
    })
  evidenceReply = (path) => {
    const second = path.includes('offset=50')
    return Promise.resolve({
      timezone: 'Asia/Beirut',
      record_kind: 'order',
      record_count: 51,
      next_offset: second ? null : 50,
      rows: [contributor],
      records: [
        {
          id: second ? 'current-order' : 'previous-order',
          values: {
            period: second ? 'explained' : 'compared',
            display_number: second ? 51 : 1,
            contributor_amount: second ? '12.55' : '46.65',
          },
        },
      ],
    })
  }
  await ask('Why did sales fall?')
  const trigger = await screen.findByRole('button', {
    name: 'View evidence for Takeaway',
  })
  fireEvent.click(trigger)
  const dialog = screen.getByRole('dialog', { name: 'Source records' })
  expect(await within(dialog).findByText('Order #1')).toBeVisible()
  expect(within(dialog).getByText('Comparison period')).toBeVisible()
  expect(within(dialog).getByText('46.65')).toBeVisible()
  expect(api.staffRequest).toHaveBeenCalledWith(
    '/restaurants/test/insights/evidence?contributor=channel%3Atakeaway%3AUSD&offset=0&limit=50',
    'POST',
    recompute,
    expect.any(AbortSignal),
  )
  fireEvent.click(within(dialog).getByRole('button', { name: 'Next records' }))
  expect(await within(dialog).findByText('Order #51')).toBeVisible()
  expect(within(dialog).getByText('Period explained')).toBeVisible()
  fireEvent(dialog, new Event('cancel', { cancelable: true }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(trigger).toHaveFocus()
  fireEvent.click(trigger)
  permissions = ['orders.read']
  fireEvent(window, new Event('staff-session-changed'))
  expect(
    await screen.findByText('Your account cannot view reports.'),
  ).toBeVisible()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.queryByText(answered.text)).not.toBeInTheDocument()
})

test('says when there is no data instead of showing a zero', async () => {
  reply = () =>
    Promise.resolve({
      ...answered,
      worded_by: 'server',
      language: 'fr',
      text: 'Aucune commande sur cette période.',
      basis: 'Établissement : Mise Demo.',
      result: {
        ...answered.result!,
        status: 'unavailable',
        unavailable: { code: 'no_data', message: 'No orders in this period.' },
        rows: [],
      },
    })
  await ask('Quelles étaient les ventes ?')
  expect(
    await screen.findByText(
      'No records match this period, so there is no figure to show.',
    ),
  ).toBeVisible()
  expect(
    screen.getByText('Aucune commande sur cette période.'),
  ).toHaveAttribute('lang', 'fr')
  expect(screen.getByText('Établissement : Mise Demo.')).toHaveAttribute(
    'lang',
    'fr',
  )
  expect(
    screen.queryByText('No orders in this period.'),
  ).not.toBeInTheDocument()
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
})

test('in Arabic the screen is right to left and explains what is missing', async () => {
  await i18next.changeLanguage('ar')
  reply = () =>
    Promise.resolve({
      status: 'not_supported',
      text: 'لا يمكنني الإجابة عن مطعم آخر.',
      worded_by: 'server',
      language: 'ar',
      not_supported_reason: 'other_restaurant',
    })
  render(<AskWorkspace />)
  // An example in Arabizi is sent exactly as written.
  fireEvent.click(
    await screen.findByRole('button', { name: 'lesh el jem3a b3na a2al?' }),
  )
  expect(document.documentElement).toHaveAttribute('dir', 'rtl')
  expect(
    await screen.findByRole('heading', {
      name: 'بياناتك لا تجيب عن هذا السؤال',
    }),
  ).toBeVisible()
  expect(
    screen.getByText(
      'يمكن عرض أرقام هذا المطعم فقط، لا أرقام مطعم أو فرع آخر.',
    ),
  ).toBeVisible()
  expect(screen.getByText('لا يمكنني الإجابة عن مطعم آخر.')).toHaveAttribute(
    'lang',
    'ar',
  )
  expect(api.staffRequest).toHaveBeenCalledWith(
    '/restaurants/test/insights/ask',
    'POST',
    { question: 'lesh el jem3a b3na a2al?' },
    expect.any(AbortSignal),
    {},
    25_000,
  )
})

test('warns not to type names and sends one question at a time', async () => {
  let finish: (answer: AskAnswer) => void = () => {}
  reply = () => new Promise((resolve) => (finish = resolve))
  render(<AskWorkspace />)
  const box = await screen.findByLabelText('Your question')
  expect(box).toHaveAccessibleDescription(
    "Do not type guests' or staff names or other personal details. Questions may be sent to an outside AI service; answers use totals only.",
  )
  fireEvent.change(box, { target: { value: 'Top dishes?' } })
  fireEvent.keyDown(box, { key: 'Enter' })
  expect(await screen.findByRole('status')).toHaveTextContent(
    'Finding the answer…',
  )
  fireEvent.keyDown(box, { key: 'Enter' })
  fireEvent.keyDown(box, { key: 'Enter' })
  const asks = () =>
    api.staffRequest.mock.calls.filter(([path]) =>
      String(path).endsWith('/insights/ask'),
    )
  expect(asks()).toHaveLength(1)
  finish(unavailable)
  expect(await screen.findByText(unavailable.text)).toBeVisible()
})

test('switching language while a question is pending does not leave the screen stuck', async () => {
  let finish: (answer: AskAnswer) => void = () => {}
  reply = () => new Promise((resolve) => (finish = resolve))
  render(<AskWorkspace />)
  const box = await screen.findByLabelText('Your question')
  fireEvent.change(box, { target: { value: 'Top dishes?' } })
  fireEvent.keyDown(box, { key: 'Enter' })
  expect(await screen.findByRole('status')).toBeVisible()
  await act(() => i18next.changeLanguage('fr'))
  finish(unavailable)
  expect(await screen.findByText(unavailable.text)).toBeVisible()
  expect(screen.queryByRole('status')).toBeNull()
  const submit = screen.getByRole('button', { name: i18next.t('ask.submit') })
  expect(submit).toBeEnabled()
  fireEvent.click(submit)
  const asks = api.staffRequest.mock.calls.filter(([path]) =>
    String(path).endsWith('/insights/ask'),
  )
  expect(asks).toHaveLength(2)
})

test('asks a signed-out visitor to sign in', async () => {
  api.restoreSession.mockRejectedValue(
    new ApiFailure(401, 'unauthenticated', 'Sign in.'),
  )
  render(<AskWorkspace />)
  expect(
    await screen.findByRole('link', { name: 'Go to staff sign in' }),
  ).toHaveAttribute('href', '#/staff')
})

test('hides the question box without reports.read', async () => {
  permissions = ['orders.read']
  render(<AskWorkspace />)
  expect(
    await screen.findByText('Your account cannot view reports.'),
  ).toBeVisible()
  expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument()
})

test('reports a lost connection and a refused request', async () => {
  reply = () => Promise.reject(new ConnectionRequired('uncertain'))
  await ask('Top dishes?')
  expect(
    await screen.findByText(
      'Could not reach the server. Check the connection and ask again.',
    ),
  ).toBeVisible()
  reply = () => Promise.reject(new ApiFailure(403, 'forbidden', 'Not allowed.'))
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(
    await screen.findByText('Your account cannot view reports.'),
  ).toBeVisible()
})
