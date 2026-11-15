import { useTranslation } from 'react-i18next'
import type { Bill } from '../api/bills'
import { money } from '../domain/menu'
import { formatRate } from '../domain/rate'

/** Printed receipt: every payment in another currency shows the rate it used (US-002a AC2). */
export function Receipt({ bill }: { bill: Bill }) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const amount = (value: Bill['total']) => money(value, language)
  return (
    // Hidden on screen (the bill above shows the same figures); print CSS shows it.
    <section hidden className="bills-receipt" aria-label={t('receipt.label')}>
      <h2>{t('receipt.title', { number: bill.display_number })}</h2>
      <p>
        {bill.table_label
          ? t('bills.table', { table: bill.table_label })
          : t('bills.takeaway')}
        {' · '}
        {new Date(bill.created_at).toLocaleString(language)}
      </p>
      <table>
        <tbody>
          {bill.lines.map((line) => (
            <tr key={line.id}>
              <td>
                {line.quantity} × {line.name}
              </td>
              <td>{amount(line.line_total)}</td>
            </tr>
          ))}
          <tr>
            <td>{t('bills.subtotal')}</td>
            <td>{amount(bill.subtotal)}</td>
          </tr>
          {bill.discounts.map((entry) => (
            <tr key={entry.id}>
              <td>{t('receipt.discount', { reason: entry.reason })}</td>
              <td>−{amount(entry.amount)}</td>
            </tr>
          ))}
          <tr>
            <td>{t('receipt.total')}</td>
            <td>{amount(bill.total)}</td>
          </tr>
          {bill.payments.map((payment) => (
            <tr key={payment.id}>
              <td>
                {t(`payments.${payment.method}`)} · {amount(payment.tendered)}
                {payment.tip && payment.tip.amount !== '0.00' && (
                  <>
                    <br />
                    {t('tips.inPayment', { amount: amount(payment.tip) })}
                  </>
                )}
                {payment.exchange_rate && (
                  <>
                    <br />
                    {t('receipt.rate', {
                      rate: formatRate(payment.exchange_rate, language),
                    })}
                  </>
                )}
                {payment.change.amount !== '0.00' && (
                  <>
                    <br />
                    {t('receipt.change', { change: amount(payment.change) })}
                  </>
                )}
              </td>
              <td>{amount(payment.applied)}</td>
            </tr>
          ))}
          {bill.tip_total && bill.tip_total.amount !== '0.00' && (
            <tr>
              <td>{t('tips.total')}</td>
              <td>{amount(bill.tip_total)}</td>
            </tr>
          )}
          <tr>
            <td>{t('receipt.balance')}</td>
            <td>{amount(bill.balance)}</td>
          </tr>
        </tbody>
      </table>
      <p>
        {bill.status === 'closed' ? t('receipt.paidInFull') : t('receipt.open')}
      </p>
    </section>
  )
}
