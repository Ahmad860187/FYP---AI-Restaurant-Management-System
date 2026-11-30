import { useEffect, useRef, useState } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { ApiFailure } from '../api/restaurant'
import { staffRequest, tenantPath } from '../api/staff'
import { cents, formatCents } from '../domain/menu'
import { EvidenceDrawer } from './EvidenceDrawer'
import './GiveawaysWorkspace.css'

type Report = components['schemas']['GiveawayReport']
type Records = components['schemas']['DiscountRecords']
type Shares = components['schemas']['ItemShareRecords']
/** What a "View records" button opens: the records behind one figure. */
type Opened = {
  currency: string
  figure: string
  label: string
  /** `discounts` lists whole discounts, `item-shares` each line's part of one. */
  source: 'discounts' | 'item-shares'
  filter: Record<string, string>
}

const PAGE = 50

/** The owner's Giveaways report (SCRUM-93): what was given away, in money. */
export function GiveawaysWorkspace() {
  const { t, i18n } = useTranslation()
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [report, setReport] = useState<Report | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [opened, setOpened] = useState<Opened | null>(null)
  const [reload, setReload] = useState(0)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const money = (amount: string, currency: string) =>
    formatCents(cents(amount), currency, i18n.language)
  const query = () => {
    const params = new URLSearchParams()
    if (start) params.set('start_date', start)
    if (start && end) params.set('end_date', end)
    return params
  }

  useEffect(() => {
    const request = new AbortController()
    staffRequest<Report>(
      `${tenantPath}/insights/giveaways?${query()}`,
      'GET',
      undefined,
      request.signal,
    )
      .then(setReport)
      .catch((failure) => {
        if (request.signal.aborted) return
        setReport(null)
        setError(failureText(failure, t))
      })
      .finally(() => {
        if (!request.signal.aborted) setLoading(false)
      })
    return () => request.abort()
    // The dates are applied with the button, not on every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reload, t])

  const open = (next: Opened, button: HTMLButtonElement) => {
    trigger.current = button
    setOpened(next)
  }

  return (
    <section className="giveaways" aria-label={t('giveaways.label')}>
      <form
        className="giveaways-period"
        onSubmit={(event) => {
          event.preventDefault()
          setLoading(true)
          setError('')
          setReload((value) => value + 1)
        }}
      >
        <label>
          {t('giveaways.from')}
          <input
            type="date"
            value={start}
            onChange={(event) => setStart(event.target.value)}
          />
        </label>
        <label>
          {t('giveaways.to')}
          <input
            type="date"
            value={end}
            min={start || undefined}
            disabled={!start}
            onChange={(event) => setEnd(event.target.value)}
          />
        </label>
        <button type="submit" disabled={loading}>
          {t('giveaways.show')}
        </button>
      </form>
      {loading && <p role="status">{t('app.loading')}</p>}
      {error && <p role="alert">{error}</p>}
      {report && !loading && (
        <>
          <p className="giveaways-basis">
            {t('giveaways.period', {
              start: report.period.start_date,
              end: report.period.end_date,
            })}
            {report.defaults_applied.length > 0 &&
              ` · ${t('giveaways.lastSeven')}`}
          </p>
          {report.currencies.length === 0 && <p>{t('giveaways.noOrders')}</p>}
          {report.currencies.map((total) => (
            <article key={total.currency} className="giveaways-currency">
              <h2>
                {t('giveaways.given', {
                  amount: money(total.total_given_away, total.currency),
                })}
                {total.share_of_sales_percent !== null && (
                  <span className="giveaways-share">
                    {' · '}
                    {t('giveaways.ofSales', {
                      percent: total.share_of_sales_percent,
                    })}
                  </span>
                )}
              </h2>
              <p>
                {t('giveaways.sales', {
                  amount: money(total.gross_sales, total.currency),
                  count: total.orders,
                })}
              </p>
              <table
                aria-label={t('giveaways.categories', {
                  currency: total.currency,
                })}
              >
                <thead>
                  <tr>
                    <th scope="col">{t('giveaways.category')}</th>
                    <th scope="col">{t('giveaways.amount')}</th>
                    <th scope="col">{t('giveaways.share')}</th>
                    <th scope="col">
                      <span className="sr-only">{t('giveaways.records')}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {total.categories.map((category) => (
                    <tr key={category.category}>
                      <th scope="row">
                        {t(
                          `giveaways.kind.${category.category}` as 'giveaways.kind.discounts',
                        )}
                      </th>
                      {category.status === 'not_recorded' ? (
                        <td colSpan={3} className="giveaways-missing">
                          {t('giveaways.notRecorded')}
                        </td>
                      ) : (
                        <>
                          <td>
                            <bdi>{money(category.amount!, total.currency)}</bdi>
                          </td>
                          <td>
                            {category.share_of_sales_percent === null
                              ? '—'
                              : `${category.share_of_sales_percent}%`}
                          </td>
                          <td>
                            <button
                              type="button"
                              onClick={(event) =>
                                open(
                                  {
                                    currency: total.currency,
                                    figure: total.total_given_away,
                                    label: t('giveaways.kind.discounts'),
                                    source: 'discounts',
                                    filter: {},
                                  },
                                  event.currentTarget,
                                )
                              }
                            >
                              {t('giveaways.view')}
                            </button>
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {total.by_reason.length > 0 && (
                <table
                  aria-label={t('giveaways.reasons', {
                    currency: total.currency,
                  })}
                >
                  <thead>
                    <tr>
                      <th scope="col">{t('giveaways.reason')}</th>
                      <th scope="col">{t('giveaways.amount')}</th>
                      <th scope="col">{t('giveaways.share')}</th>
                      <th scope="col">{t('giveaways.count')}</th>
                      <th scope="col">
                        <span className="sr-only">
                          {t('giveaways.records')}
                        </span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {total.by_reason.map((reason) => (
                      <tr key={reason.reason_id}>
                        <th scope="row">{reason.reason_label}</th>
                        <td>
                          <bdi>{money(reason.amount, total.currency)}</bdi>
                        </td>
                        <td>
                          {reason.share_of_sales_percent === null
                            ? '—'
                            : `${reason.share_of_sales_percent}%`}
                        </td>
                        <td>
                          {t('giveaways.discounts', {
                            count: reason.discounts,
                            orders: reason.orders,
                          })}
                        </td>
                        <td>
                          <button
                            type="button"
                            onClick={(event) =>
                              open(
                                {
                                  currency: total.currency,
                                  figure: reason.amount,
                                  label: reason.reason_label,
                                  source: 'discounts',
                                  filter: { reason_id: reason.reason_id },
                                },
                                event.currentTarget,
                              )
                            }
                          >
                            {t('giveaways.view')}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <Breakdown
                label={t('giveaways.services', { currency: total.currency })}
                heading={t('giveaways.serviceName')}
                rows={total.by_service.map((row) => ({
                  key: row.service,
                  name: t(
                    `giveaways.service.${row.service}` as 'giveaways.service.morning',
                  ),
                  amount: money(row.amount, total.currency),
                  share: row.share_of_sales_percent,
                  count: t('giveaways.discounts', {
                    count: row.discounts,
                    orders: row.orders,
                  }),
                  opened: {
                    currency: total.currency,
                    figure: row.amount,
                    label: t(
                      `giveaways.service.${row.service}` as 'giveaways.service.morning',
                    ),
                    source: 'discounts',
                    filter: { service: row.service },
                  },
                }))}
                open={open}
              />
              {total.by_item.length > 0 && (
                <Breakdown
                  label={t('giveaways.items', { currency: total.currency })}
                  heading={t('giveaways.item')}
                  rows={total.by_item.map((row) => {
                    const name =
                      row.menu_item_id === null
                        ? t('giveaways.unallocated')
                        : row.item_label
                    const filter: Record<string, string> =
                      row.menu_item_id === null
                        ? { unallocated: 'true' }
                        : { menu_item_id: row.menu_item_id }
                    return {
                      key: row.menu_item_id ?? 'unallocated',
                      name,
                      amount: money(row.amount, total.currency),
                      share: row.share_of_sales_percent,
                      count: t('giveaways.lines', {
                        count: row.lines,
                        orders: row.orders,
                      }),
                      opened: {
                        currency: total.currency,
                        figure: row.amount,
                        label: name,
                        source: 'item-shares',
                        filter,
                      },
                    }
                  })}
                  open={open}
                />
              )}
            </article>
          ))}
          <ul className="giveaways-notes">
            {report.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
          {opened && (
            <RecordsDrawer
              report={report}
              opened={opened}
              money={money}
              close={() => {
                setOpened(null)
                trigger.current?.focus()
              }}
            />
          )}
        </>
      )}
    </section>
  )
}

function failureText(failure: unknown, t: TFunction) {
  if (failure instanceof ApiFailure) {
    if (failure.status === 401) return t('giveaways.signIn')
    if (failure.status === 403) return t('giveaways.denied')
    if (failure.code === 'period_too_long') return t('giveaways.tooLong')
    if (failure.status === 422) return failure.message
  }
  return t('giveaways.failed')
}

type Row = {
  key: string
  name: string
  amount: string
  share: string | null
  count: string
  opened: Opened
}

/** One breakdown of the total (by service or by item), each row opening its records. */
function Breakdown({
  label,
  heading,
  rows,
  open,
}: {
  label: string
  heading: string
  rows: Row[]
  open: (next: Opened, button: HTMLButtonElement) => void
}) {
  const { t } = useTranslation()
  return (
    <table aria-label={label}>
      <thead>
        <tr>
          <th scope="col">{heading}</th>
          <th scope="col">{t('giveaways.amount')}</th>
          <th scope="col">{t('giveaways.share')}</th>
          <th scope="col">{t('giveaways.count')}</th>
          <th scope="col">
            <span className="sr-only">{t('giveaways.records')}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            <th scope="row">{row.name}</th>
            <td>
              <bdi>{row.amount}</bdi>
            </td>
            <td>{row.share === null ? '—' : `${row.share}%`}</td>
            <td>{row.count}</td>
            <td>
              <button
                type="button"
                onClick={(event) => open(row.opened, event.currentTarget)}
              >
                {t('giveaways.view')}
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The records behind one figure, for the same period, with their sum (AC2). */
function RecordsDrawer({
  report,
  opened,
  money,
  close,
}: {
  report: Report
  opened: Opened
  money: (amount: string, currency: string) => string
  close: () => void
}) {
  const { t } = useTranslation()
  const [pages, setPages] = useState<(Records | Shares)[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [offset, setOffset] = useState(0)

  useEffect(() => {
    const request = new AbortController()
    const params = new URLSearchParams({
      start_date: report.period.start_date,
      end_date: report.period.end_date,
      offset: String(offset),
      limit: String(PAGE),
    })
    for (const [key, value] of Object.entries(opened.filter))
      params.set(key, value)
    staffRequest<Records | Shares>(
      `${tenantPath}/insights/giveaways/${opened.source}?${params}`,
      'GET',
      undefined,
      request.signal,
    )
      .then((page) =>
        setPages((done) => (offset === 0 ? [page] : [...done, page])),
      )
      .catch((failure) => {
        if (!request.signal.aborted) setError(failureText(failure, t))
      })
      .finally(() => {
        if (!request.signal.aborted) setBusy(false)
      })
    return () => request.abort()
  }, [offset, opened, report, t])

  const first = pages[0]
  // No matching discount at all is a sum of zero, not a missing figure.
  const sum =
    first?.totals.find((item) => item.currency === opened.currency)?.amount ??
    '0.00'
  const figure = opened.figure
  // Each page is its own read: if a later page reports another count or total, the
  // records were edited between pages, so they cannot be shown as one reconciled list.
  const drifted = pages.some(
    (page) =>
      page.record_count !== first.record_count ||
      JSON.stringify(page.totals) !== JSON.stringify(first.totals),
  )
  const next = drifted ? null : (pages.at(-1)?.next_offset ?? null)
  return (
    <EvidenceDrawer
      id="giveaways-evidence"
      title={t(
        opened.source === 'discounts'
          ? 'giveaways.recordsTitle'
          : 'giveaways.sharesTitle',
      )}
      context={opened.label}
      closeLabel={t('giveaways.close')}
      onClose={close}
      busy={busy}
    >
      {error && <p role="alert">{error}</p>}
      {drifted && (
        <p className="giveaways-reconcile" role="alert">
          {t('giveaways.pagesChanged')}
        </p>
      )}
      {first && !drifted && cents(sum) === cents(figure) && (
        <p className="giveaways-reconcile">
          {t('giveaways.reconcile', {
            sum: money(sum, opened.currency),
            figure: money(figure, opened.currency),
          })}
        </p>
      )}
      {first && !drifted && cents(sum) !== cents(figure) && (
        <p className="giveaways-reconcile" role="alert">
          {t('giveaways.changed', {
            sum: money(sum, opened.currency),
            figure: money(figure, opened.currency),
          })}
        </p>
      )}
      {first && first.record_count === 0 && <p>{t('giveaways.none')}</p>}
      <ul className="giveaways-records">
        {pages.flatMap((page) =>
          'unallocated' in page
            ? page.records
                .filter((record) => record.currency === opened.currency)
                .map((record) => (
                  <li key={`${record.discount_id}:${record.order_item_id}`}>
                    <strong>
                      {t('giveaways.order', {
                        number: record.display_number,
                        date: record.business_date,
                      })}
                    </strong>{' '}
                    ·{' '}
                    {record.order_item_id === null
                      ? t('giveaways.unallocated')
                      : `${record.item_label} × ${record.quantity}`}{' '}
                    ·{' '}
                    <bdi>
                      {t('giveaways.shareOf', {
                        share: money(record.share, record.currency),
                        discount: money(
                          record.discount_amount,
                          record.currency,
                        ),
                      })}
                    </bdi>
                  </li>
                ))
            : page.records
                .filter((record) => record.currency === opened.currency)
                .map((record) => (
                  <li key={record.discount_id}>
                    <strong>
                      {t('giveaways.order', {
                        number: record.display_number,
                        date: record.business_date,
                      })}
                    </strong>{' '}
                    · <bdi>{money(record.amount, record.currency)}</bdi> ·{' '}
                    {record.reason_label}
                    {record.percent !== null && ` · ${record.percent}%`}
                  </li>
                )),
        )}
      </ul>
      {next !== null && (
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            setOffset(next)
          }}
        >
          {t('giveaways.more')}
        </button>
      )}
    </EvidenceDrawer>
  )
}
