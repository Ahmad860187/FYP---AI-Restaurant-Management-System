import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { takePayment } from '../api/bills'
import type { Bill, PaymentBody } from '../api/bills'
import { requireConnection } from '../connectivity'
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
  const [tip, setTip] = useState(unconfirmed?.body.tip ?? '')
  // Still on the wire when the cashier comes back to the bill: wait for that request.
  // Looked up once, so an answer that lands before the effect below runs is not missed.
  const [inFlight] = useState(() => runningAttempt<Bill>(scope))
  const [saving, setSaving] = useState(() => !!inFlight)
  const [error, setError] = useState('')
  const other = bill.balance_in_other_currency
  // What is owed in the chosen currency, as computed by the server.
  const owed =
    currency === bill.balance.currency
      ? bill.balance
      : other?.currency === currency
        ? other
        : null

  /** Clear the draft and put the updated bill and its notice on screen. */
  function recorded(updated: Bill) {
    setAmount('')
    setTip('')
    const last = updated.payments[updated.payments.length - 1]
    onRecorded(
      updated,
      bill.status === 'closed'
        ? t('tips.recorded')
        : updated.status === 'closed'
          ? last && last.change.amount !== '0.00'
            ? t('payments.settledWithChange', {
                change: money(last.change, language),
              })
            : t('payments.settled')
          : t('payments.recorded', {
              balance: money(updated.balance, language),
            }),
    )
  }
  function failed(e: unknown) {
    // A refusal means nothing was recorded; anything else may have been.
    setError(isRefusal(e) ? e.message : t('payments.connectionFailed'))
  }
  // The latest handlers for a request that answers after a later render, so following
  // it never resubscribes (and never handles the same answer twice).
  const handlers = useRef({ recorded, failed })
  useEffect(() => {
    handlers.current = { recorded, failed }
  })

  // A payment sent from this bill before the panel was last unmounted, possibly from a
  // Bills screen the cashier has since left: follow that request instead of offering to
  // send it again. Its result reaches the screen from here, since the panel that sent it
  // is gone.
  useEffect(() => {
    if (!inFlight) return
    let active = true
    inFlight
      .then((updated) => {
        if (active) handlers.current.recorded(updated)
      })
      .catch((e: unknown) => {
        if (active) handlers.current.failed(e)
      })
      .finally(() => {
        if (active) setSaving(false)
      })
    return () => {
      active = false
    }
  }, [inFlight])

  async function record() {
    if (saving || (!unconfirmed && !amount.trim())) return
    // Offline: send nothing and store nothing, so the panel stays editable instead of
    // locking on a payment that never left the device.
    try {
      requireConnection()
    } catch (e) {
      setError(e instanceof Error ? e.message : t('payments.connectionFailed'))
      return
    }
    setSaving(true)
    setError('')
    try {
      // Resumes an unconfirmed payment exactly as it was sent, with the same key.
      recorded(
        await sendAttempt<PaymentBody, Bill>(
          scope,
          unconfirmed?.body ?? {
            method,
            currency,
            amount: amount.trim(),
            ...(tip.trim() && !/^0*(\.0*)?$/.test(tip.trim())
              ? { tip: tip.trim() }
              : {}),
          },
          (body, key) => takePayment(bill.order_id, body, key),
        ),
      )
    } catch (e) {
      failed(e)
    } finally {
      setSaving(false)
    }
  }

  return (
    <fieldset className="bills-payment-panel" disabled={saving}>
      <legend>
        {t(bill.status === 'closed' ? 'tips.add' : 'payments.take')}
      </legend>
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
                setTip('')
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
          {owed && bill.status === 'open' && (
            <button
              onClick={() => {
                const value = tip.trim() || '0'
                if (!/^\d+(\.\d{1,2})?$/.test(value)) {
                  setError(t('tips.invalid'))
                  return
                }
                const [whole, fraction = ''] = value.split('.')
                const tipCents =
                  BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'))
                const [owedWhole, owedFraction] = owed.amount.split('.')
                const total =
                  BigInt(owedWhole) * 100n + BigInt(owedFraction) + tipCents
                setAmount(
                  `${total / 100n}.${(total % 100n).toString().padStart(2, '0')}`,
                )
              }}
            >
              {t('payments.exact', { amount: money(owed, language) })}
            </button>
          )}
        </div>
        <label className="payment-tip-field">
          {t('tips.amount', { currency })}
          <input
            inputMode="decimal"
            value={tip}
            placeholder="0.00"
            onChange={(event) => {
              const value = event.target.value
              setTip(value)
              if (bill.status === 'closed') setAmount(value)
            }}
          />
        </label>
        <p className="bills-hint">{t('tips.included')}</p>
      </fieldset>
      <button
        className="primary-button"
        disabled={
          !unconfirmed &&
          (!amount.trim() ||
            (bill.status === 'closed' &&
              (!tip.trim() || /^0*(\.0*)?$/.test(tip.trim()))))
        }
        onClick={() => void record()}
      >
        {saving
          ? t('bills.saving')
          : unconfirmed
            ? t('payments.retry')
            : t(bill.status === 'closed' ? 'tips.add' : 'payments.record')}
      </button>
      {error && (
        <p className="bills-error" role="alert">
          {error}
        </p>
      )}
    </fieldset>
  )
}
