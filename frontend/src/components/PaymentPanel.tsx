import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { takePayment } from '../api/bills'
import type { Bill, PaymentBody } from '../api/bills'
import {
  isRefusal,
  pendingAttempt,
  runningAttempt,
  sendAttempt,
} from '../domain/attempts'
import { money } from '../domain/menu'
import { formatRate } from '../domain/rate'

type Props = { bill: Bill; onRecorded: (bill: Bill, notice: string) => void }

const paymentScope = (order: string) => `payment:${order}`

/** Take one payment at a time; the server converts it and returns the new balance. */
export function PaymentPanel({ bill, onRecorded }: Props) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const scope = paymentScope(bill.order_id)
  // A payment sent earlier with no answer: it is stored per bill outside this panel,
  // so leaving the bill and coming back retries it with its original key.
  const unconfirmed = pendingAttempt<PaymentBody>(scope)
  const [method, setMethod] = useState<PaymentBody['method']>(
    unconfirmed?.body.method ?? 'cash',
  )
  const [currency, setCurrency] = useState<PaymentBody['currency']>(
    unconfirmed?.body.currency ?? bill.balance.currency,
  )
  const [amount, setAmount] = useState(unconfirmed?.body.amount ?? '')
  // Still on the wire when the cashier comes back to the bill: wait for it.
  const [saving, setSaving] = useState(() => !!runningAttempt(scope))
  const [error, setError] = useState('')
  const other = bill.balance_in_other_currency
  // What is owed in the chosen currency, as computed by the server.
  const owed =
    currency === bill.balance.currency
      ? bill.balance
      : other?.currency === currency
        ? other
        : null

  // A payment sent from this bill before the panel was last unmounted: follow that
  // request instead of offering to send it again, then clear the draft it restored.
  useEffect(() => {
    const sent = runningAttempt<Bill>(scope)
    if (!sent) return
    let active = true
    sent
      .then(() => {
        if (active) setAmount('')
      })
      .catch((e: unknown) => {
        if (active)
          setError(isRefusal(e) ? e.message : t('payments.connectionFailed'))
      })
      .finally(() => {
        if (active) setSaving(false)
      })
    return () => {
      active = false
    }
  }, [scope, t])

  async function record() {
    if (saving || (!unconfirmed && !amount.trim())) return
    setSaving(true)
    setError('')
    try {
      // Resumes an unconfirmed payment exactly as it was sent, with the same key.
      const updated = await sendAttempt<PaymentBody, Bill>(
        scope,
        unconfirmed?.body ?? { method, currency, amount: amount.trim() },
        (body, key) => takePayment(bill.order_id, body, key),
      )
      setAmount('')
      const last = updated.payments[updated.payments.length - 1]
      onRecorded(
        updated,
        updated.status === 'closed'
          ? last && last.change.amount !== '0.00'
            ? t('payments.settledWithChange', {
                change: money(last.change, language),
              })
            : t('payments.settled')
          : t('payments.recorded', {
              balance: money(updated.balance, language),
            }),
      )
    } catch (e) {
      // A refusal means nothing was recorded; anything else may have been.
      setError(isRefusal(e) ? e.message : t('payments.connectionFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <fieldset className="bills-payment-panel" disabled={saving}>
      <legend>{t('payments.take')}</legend>
      {unconfirmed && !saving && (
        <p className="bills-error" role="alert">
          {t('payments.unconfirmed')}
        </p>
      )}
      {/* Locked while a sent payment is unconfirmed: only its retry is allowed. */}
      <fieldset className="bills-plain" disabled={!!unconfirmed}>
        <div
          className="bills-choices"
          role="group"
          aria-label={t('payments.method')}
        >
          {(['cash', 'card'] as const).map((value) => (
            <button
              key={value}
              aria-pressed={method === value}
              onClick={() => setMethod(value)}
            >
              {t(`payments.${value}`)}
            </button>
          ))}
        </div>
        <div
          className="bills-choices"
          role="group"
          aria-label={t('payments.currency')}
        >
          {(['USD', 'LBP'] as const).map((value) => (
            <button
              key={value}
              aria-pressed={currency === value}
              disabled={value !== bill.balance.currency && !other}
              onClick={() => {
                setCurrency(value)
                setAmount('')
              }}
            >
              {value}
            </button>
          ))}
        </div>
        {bill.exchange_rate && (
          <p className="bills-step">
            {t('payments.rate', {
              rate: formatRate(bill.exchange_rate.lbp_per_usd, language),
            })}
          </p>
        )}
        <div className="bills-choices">
          <label>
            {t('payments.amount', { currency })}
            <input
              inputMode="decimal"
              value={amount}
              placeholder="0.00"
              onChange={(event) => setAmount(event.target.value)}
            />
          </label>
          {owed && (
            <button onClick={() => setAmount(owed.amount)}>
              {t('payments.exact', { amount: money(owed, language) })}
            </button>
          )}
        </div>
      </fieldset>
      <button
        className="primary-button"
        disabled={!unconfirmed && !amount.trim()}
        onClick={() => void record()}
      >
        {saving
          ? t('bills.saving')
          : unconfirmed
            ? t('payments.retry')
            : t('payments.record')}
      </button>
      {error && (
        <p className="bills-error" role="alert">
          {error}
        </p>
      )}
    </fieldset>
  )
}
