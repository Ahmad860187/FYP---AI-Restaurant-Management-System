import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { staffRequest, tenantPath } from '../api/staff'
import type { components } from '../api/schema'

const parts = ['morning', 'lunch', 'evening'] as const
type Plan = components['schemas']['PrepPlan']

export function PrepSuggestions() {
  const { t } = useTranslation()
  const [plan, setPlan] = useState<Plan | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function suggest(data: FormData) {
    setBusy(true)
    setError('')
    setPlan(null)
    const query = new URLSearchParams({
      business_date: String(data.get('business_date')),
    })
    for (const part of parts)
      query.set(part + '_bookings', String(data.get(part)))
    try {
      setPlan(
        await staffRequest<Plan>(
          tenantPath + '/insights/prep-suggestions?' + query.toString(),
        ),
      )
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('prep.error'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="kitchen-prep">
      <summary>{t('prep.heading')}</summary>
      <p>{t('prep.bookingsHelp')}</p>
      <form
        className="kitchen-controls"
        onSubmit={(event) => {
          event.preventDefault()
          void suggest(new FormData(event.currentTarget))
        }}
      >
        <label>
          {t('prep.date')}
          <input type="date" name="business_date" required />
        </label>
        {parts.map((part) => (
          <label key={part}>
            {t(`prep.${part}`)}
            <input
              type="number"
              name={part}
              min={0}
              max={1000}
              inputMode="numeric"
              required
            />
          </label>
        ))}
        <button disabled={busy}>{t('prep.calculate')}</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {plan && (
        <>
          <p role="status">
            {t('prep.sample', {
              date: plan.business_date,
              timezone: plan.timezone,
              count: plan.sample_days,
            })}
          </p>
          {plan.sample_days === 0 ? (
            <p>{t('prep.noHistory')}</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">{t('prep.dish')}</th>
                  {parts.map((part) => (
                    <th key={part} scope="col">
                      {t(`prep.${part}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {plan.rows.map((row) => (
                  <tr key={row.item_id}>
                    <th scope="row">{row.item}</th>
                    {parts.map((part) => (
                      <td key={part}>{row[part] ?? t('prep.noItemHistory')}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </details>
  )
}
