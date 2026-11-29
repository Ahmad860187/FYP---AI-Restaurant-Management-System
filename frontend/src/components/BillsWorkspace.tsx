import { requireConnection } from '../connectivity'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import {
  getBill,
  getBills,
  getDiscountReasons,
  giveDiscount,
  setExchangeRate,
} from '../api/bills'
import type {
  Bill,
  BillSummary,
  DiscountBody,
  DiscountReason,
} from '../api/bills'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import {
  beginAttempt,
  isRefusal,
  pendingAttempt,
  settleAttempt,
} from '../domain/attempts'
import { money } from '../domain/menu'
import { formatRate } from '../domain/rate'
import { PaymentPanel } from './PaymentPanel'
import { Receipt } from './Receipt'
import { TableIncidents } from './TableIncidents'
import './BillsWorkspace.css'

// One tap each: reason, size, confirm, so a discount takes seconds (US-003a AC3).
const QUICK_PERCENTS = ['10', '15', '20', '50']

type Size = { percent: string } | { amount: string }

const discountScope = (order: string) => `discount:${order}`

export function BillsWorkspace() {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const [access, setAccess] = useState<StaffAccess | null>(null)
  const [auth, setAuth] = useState(true)
  const [initializing, setInitializing] = useState(true)
  const [error, setError] = useState('')
  const [summaries, setSummaries] = useState<BillSummary[]>([])
  const [selected, setSelected] = useState('')
  const [bill, setBill] = useState<Bill | null>(null)
  const [reasons, setReasons] = useState<DiscountReason[]>([])
  const [reason, setReason] = useState('')
  const [size, setSize] = useState<Size | null>(null)
  const [customAmount, setCustomAmount] = useState('')
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)
  const [billReload, setBillReload] = useState(0)
  const [rateDraft, setRateDraft] = useState('')
  // The bill on screen; late responses for other bills must not replace it.
  const shown = useRef('')
  const canDiscount = !!access?.permissions.includes('discounts.apply')
  const canPay = !!access?.permissions.includes('orders.create')
  const canSetRate = !!access?.permissions.includes('menu.prices.update')
  const unconfirmed = bill
    ? pendingAttempt<DiscountBody>(discountScope(bill.order_id))
    : null

  useEffect(() => {
    let active = true
    async function initialize() {
      try {
        await restoreSession()
        const rights = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (!active) return
        setAccess(rights)
        if (!rights.permissions.includes('orders.read')) {
          setError(t('bills.noPermission'))
          return
        }
        const [list, configured] = await Promise.all([
          getBills(),
          rights.permissions.includes('discounts.apply')
            ? getDiscountReasons()
            : Promise.resolve([]),
        ])
        if (!active) return
        setSummaries(list)
        setReasons(configured)
        setSelected((previous) => {
          shown.current = previous || list[0]?.order_id || ''
          return shown.current
        })
      } catch (e) {
        if (!active) return
        if (e instanceof ApiFailure && e.status === 401) setAuth(false)
        else setError(e instanceof Error ? e.message : t('bills.loadError'))
      } finally {
        if (active) setInitializing(false)
      }
    }
    void initialize()
    return () => {
      active = false
    }
  }, [reload, t])

  // Refresh (reload) refetches the selected bill too, not only the list.
  useEffect(() => {
    if (!selected) return
    const controller = new AbortController()
    getBill(selected, controller.signal)
      .then((loaded) => {
        if (!controller.signal.aborted) setBill(loaded)
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted)
          setError(e instanceof Error ? e.message : t('bills.loadError'))
      })
    return () => controller.abort()
  }, [selected, reload, billReload, t])

  function choose(order: string) {
    if (shown.current === order) {
      setError('')
      setBillReload((n) => n + 1)
      return
    }
    shown.current = order
    setSelected(order)
    setBill(null)
    // An unconfirmed discount on this bill comes back exactly as it was sent.
    const resumed = pendingAttempt<DiscountBody>(discountScope(order))?.body
    setReason(resumed?.reason_id ?? '')
    setSize(resumed?.percent ? { percent: resumed.percent } : null)
    setCustomAmount(resumed?.amount ?? '')
    setNotice('')
    setError('')
  }

  /** Returns whether the updated bill is still the one on screen. */
  function show(updated: Bill): boolean {
    const onScreen = updated.order_id === shown.current
    if (onScreen) setBill(updated)
    setSummaries((list) =>
      list.map((entry) =>
        entry.order_id === updated.order_id
          ? {
              ...entry,
              total: updated.total,
              balance: updated.balance,
              status: updated.status,
            }
          : entry,
      ),
    )
    return onScreen
  }

  async function confirmDiscount() {
    const chosen: Size | null =
      size ?? (customAmount.trim() ? { amount: customAmount.trim() } : null)
    if (!bill || saving || (!unconfirmed && (!reason || !chosen))) return
    try {
      requireConnection()
    } catch (error) {
      setError(
        error instanceof Error ? error.message : t('bills.connectionFailed'),
      )
      return
    }
    const order = bill.order_id
    const scope = discountScope(order)
    // Resumes an unconfirmed discount with its original body and key.
    const { body, key } = beginAttempt<DiscountBody>(
      scope,
      unconfirmed?.body ?? { reason_id: reason, ...chosen! },
    )
    setSaving(true)
    setError('')
    try {
      const updated = await giveDiscount(order, body, key)
      settleAttempt(scope)
      if (!show(updated)) return
      setReason('')
      setSize(null)
      setCustomAmount('')
      setNotice(
        t('bills.discountGiven', {
          total: money(updated.balance, language),
        }),
      )
    } catch (e) {
      // A refusal means nothing was applied; anything else may have been.
      if (isRefusal(e)) settleAttempt(scope)
      if (shown.current === order)
        setError(isRefusal(e) ? e.message : t('bills.connectionFailed'))
    } finally {
      setSaving(false)
    }
  }

  async function saveRate() {
    if (!rateDraft.trim()) return
    setError('')
    try {
      const saved = await setExchangeRate(rateDraft.trim())
      setRateDraft('')
      setNotice(
        t('payments.rateSaved', {
          rate: formatRate(saved.lbp_per_usd, language),
        }),
      )
      // Refetch through the guarded effects so the bill on screen stays the selected one.
      setReload((n) => n + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('bills.loadError'))
    }
  }

  if (initializing)
    return <section className="bills-notice">{t('bills.connecting')}</section>
  if (!auth)
    return (
      <section className="bills-notice">
        <h2>{t('bills.signInTitle')}</h2>
        <p>{t('bills.signInText')}</p>
        <a className="primary-button" href="#/staff">
          {t('bills.signInLink')}
        </a>
      </section>
    )
  return (
    <section className="bills-workspace" aria-label={t('bills.label')}>
      <nav className="bills-list" aria-label={t('bills.today')}>
        <div className="bills-list-heading">
          <h2>{t('bills.today')}</h2>
          <button onClick={() => setReload((n) => n + 1)}>
            {t('bills.refresh')}
          </button>
        </div>
        {canSetRate && (
          <form
            className="bills-rate"
            onSubmit={(event) => {
              event.preventDefault()
              void saveRate()
            }}
          >
            <label>
              {t('payments.setRate')}
              <input
                inputMode="decimal"
                value={rateDraft}
                // Empty until a rate is set, so no made-up number looks like a real rate.
                placeholder={bill?.exchange_rate?.lbp_per_usd}
                onChange={(event) => setRateDraft(event.target.value)}
              />
            </label>
            <button disabled={!rateDraft.trim()}>
              {t('payments.saveRate')}
            </button>
          </form>
        )}
        {!summaries.length && !error && <p>{t('bills.none')}</p>}
        {summaries.map((entry) => (
          <button
            key={entry.order_id}
            aria-current={entry.order_id === selected ? 'true' : undefined}
            onClick={() => choose(entry.order_id)}
          >
            <strong>
              {t('bills.order', { number: entry.display_number })}
            </strong>
            <span>
              {entry.table_label
                ? t('bills.table', { table: entry.table_label })
                : t('bills.takeaway')}
            </span>
            <span>
              {entry.status === 'closed'
                ? t('bills.paid')
                : money(entry.balance, language)}
            </span>
          </button>
        ))}
      </nav>
      <div className="bills-detail">
        {error && (
          <p className="bills-error" role="alert">
            {error}
          </p>
        )}
        {notice && (
          <p className="bills-notice-line" role="status">
            {notice}
          </p>
        )}
        {bill && (
          <>
            <h2>
              {t('bills.order', { number: bill.display_number })}
              {' · '}
              {bill.table_label
                ? t('bills.table', { table: bill.table_label })
                : t('bills.takeaway')}
            </h2>
            <table className="bills-lines">
              <tbody>
                {bill.lines.map((line) => (
                  <tr key={line.id}>
                    <td>
                      {line.quantity} × {line.name}
                    </td>
                    <td>{money(line.line_total, language)}</td>
                  </tr>
                ))}
                <tr className="bills-subtotal">
                  <td>{t('bills.subtotal')}</td>
                  <td>{money(bill.subtotal, language)}</td>
                </tr>
                {bill.discounts.map((entry) => (
                  <tr key={entry.id} className="bills-discount">
                    <td>
                      {t('bills.discountLine', {
                        reason: entry.reason,
                        by: entry.applied_by,
                      })}
                      {entry.percent &&
                        ` (${entry.percent.replace(/\.?0+$/, '')}%)`}
                    </td>
                    <td>−{money(entry.amount, language)}</td>
                  </tr>
                ))}
                <tr className="bills-subtotal">
                  <td>{t('bills.total')}</td>
                  <td>{money(bill.total, language)}</td>
                </tr>
                {bill.payments.map((payment) => (
                  <tr key={payment.id} className="bills-payment">
                    <td>
                      {t(`payments.${payment.method}`)} ·{' '}
                      {money(payment.tendered, language)}
                      {payment.tip && payment.tip.amount !== '0.00' && (
                        <small>
                          {t('tips.inPayment', {
                            amount: money(payment.tip, language),
                          })}
                        </small>
                      )}
                      {payment.exchange_rate &&
                        ' · ' +
                          t('payments.rate', {
                            rate: formatRate(payment.exchange_rate, language),
                          })}
                      {payment.change.amount !== '0.00' &&
                        ' · ' +
                          t('receipt.change', {
                            change: money(payment.change, language),
                          })}
                    </td>
                    <td>−{money(payment.applied, language)}</td>
                  </tr>
                ))}
                {bill.tip_total && bill.tip_total.amount !== '0.00' && (
                  <tr className="bills-tip-total">
                    <td>{t('tips.total')}</td>
                    <td>{money(bill.tip_total, language)}</td>
                  </tr>
                )}
                <tr className="bills-total">
                  <td>{t('bills.owed')}</td>
                  <td>
                    {money(bill.balance, language)}
                    {bill.balance_in_other_currency &&
                      bill.status === 'open' && (
                        <small>
                          {t('payments.orOther', {
                            amount: money(
                              bill.balance_in_other_currency,
                              language,
                            ),
                          })}
                        </small>
                      )}
                  </td>
                </tr>
              </tbody>
            </table>
            <div className="bills-actions">
              {bill.status === 'closed' && (
                <strong className="bills-paid">
                  {t('receipt.paidInFull')}
                </strong>
              )}
              <button onClick={() => window.print()}>
                {t('receipt.print')}
              </button>
            </div>
            {canPay && bill.channel === 'dine_in' && bill.status === 'open' && (
              <TableIncidents key={bill.order_id} order={bill.order_id} />
            )}
            <Receipt bill={bill} />
            {canPay && (
              <PaymentPanel
                key={bill.order_id}
                bill={bill}
                onRecorded={(updated, message) => {
                  if (show(updated)) setNotice(message)
                }}
              />
            )}
            {canDiscount && bill.status === 'open' && (
              <fieldset className="bills-discount-panel" disabled={saving}>
                <legend>{t('bills.giveDiscount')}</legend>
                {unconfirmed && !saving && (
                  <p className="bills-error" role="alert">
                    {t('bills.unconfirmedDiscount')}
                  </p>
                )}
                {/* Locked while a sent discount is unconfirmed: only its retry is allowed. */}
                <fieldset className="bills-plain" disabled={!!unconfirmed}>
                  <p className="bills-step">{t('bills.pickReason')}</p>
                  <div className="bills-choices">
                    {reasons.map((entry) => (
                      <button
                        key={entry.id}
                        aria-pressed={reason === entry.id}
                        onClick={() => setReason(entry.id)}
                      >
                        {entry.label}
                      </button>
                    ))}
                  </div>
                  <p className="bills-step">{t('bills.pickSize')}</p>
                  <div className="bills-choices">
                    {QUICK_PERCENTS.map((percent) => (
                      <button
                        key={percent}
                        aria-pressed={
                          !!size &&
                          'percent' in size &&
                          size.percent === percent
                        }
                        onClick={() => {
                          setSize({ percent })
                          setCustomAmount('')
                        }}
                      >
                        {percent}%
                      </button>
                    ))}
                    <label>
                      {t('bills.amountOff', { currency: bill.total.currency })}
                      <input
                        inputMode="decimal"
                        value={customAmount}
                        placeholder="0.00"
                        onChange={(event) => {
                          setCustomAmount(event.target.value)
                          setSize(null)
                        }}
                      />
                    </label>
                  </div>
                </fieldset>
                <button
                  className="primary-button"
                  disabled={
                    !unconfirmed && (!reason || (!size && !customAmount.trim()))
                  }
                  onClick={() => void confirmDiscount()}
                >
                  {saving
                    ? t('bills.saving')
                    : unconfirmed
                      ? t('bills.retryDiscount')
                      : t('bills.confirmDiscount')}
                </button>
                {!reason && !unconfirmed && (
                  <p className="bills-hint">{t('bills.reasonRequired')}</p>
                )}
              </fieldset>
            )}
          </>
        )}
      </div>
    </section>
  )
}
