import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import { takePayment } from '../api/bills'
import type { Bill, PaymentBody } from '../api/bills'
import { money } from '../domain/menu'
import { formatRate } from '../domain/rate'

type Props = { bill: Bill; onRecorded: (bill: Bill, notice: string) => void }

/** Take one payment at a time; the server converts it and returns the new balance. */
export function PaymentPanel({ bill, onRecorded }: Props) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const [method, setMethod] = useState<PaymentBody['method']>('cash')
  const [currency, setCurrency] = useState<PaymentBody['currency']>(
    bill.balance.currency,
  )
  const [amount, setAmount] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const attempt = useRef<{ body: string; key: string } | null>(null)
  const other = bill.balance_in_other_currency
  // What is owed in the chosen currency, as computed by the server.
  const owed =
    currency === bill.balance.currency
      ? bill.balance
      : other?.currency === currency
        ? other
        : null

  async function record() {
    if (saving || !amount.trim()) return
    const body: PaymentBody = { method, currency, amount: amount.trim() }
    const serialized = JSON.stringify([bill.order_id, body])
    const key =
      attempt.current?.body === serialized
        ? attempt.current.key
        : crypto.randomUUID()
    attempt.current = { body: serialized, key }
    setSaving(true)
    setError('')
    try {
      const updated = await takePayment(bill.order_id, body, key)
      attempt.current = null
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
      setError(
        e instanceof ApiFailure ? e.message : t('payments.connectionFailed'),
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <fieldset className="bills-payment-panel" disabled={saving}>
      <legend>{t('payments.take')}</legend>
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
      <button
        className="primary-button"
        disabled={!amount.trim()}
        onClick={() => void record()}
      >
        {saving ? t('bills.saving') : t('payments.record')}
      </button>
      {error && (
        <p className="bills-error" role="alert">
          {error}
        </p>
      )}
    </fieldset>
  )
}
