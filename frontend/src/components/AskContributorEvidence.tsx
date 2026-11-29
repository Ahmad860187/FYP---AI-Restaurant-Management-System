import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { metricText } from '../domain/metricText'
import { SourceEvidence } from './SourceEvidence'

type Schemas = components['schemas']
const timestamps = new Set([
  'created_at',
  'changed_at',
  'started_at',
  'ready_at',
  'ended_at',
  'served_at',
])

function SourceFields({
  fields,
  timezone,
}: {
  fields: Record<string, unknown>
  timezone: string
}) {
  const { t, i18n } = useTranslation()
  function localized(key: string, value: unknown) {
    if (typeof value !== 'string') return String(value ?? '—')
    if (timestamps.has(key))
      return new Date(value).toLocaleString(i18n.language, {
        timeZone: timezone,
      })
    if (key === 'unit' && value === 'minutes') return t('ask.units.minutes')
    if (key === 'unit')
      return t(`evidence.units.${value}` as 'evidence.units.hours', {
        defaultValue: value,
      })
    if (['channel', 'period', 'cost_basis'].includes(key))
      return t(`evidence.filters.${value}` as 'evidence.filters.dine_in', {
        defaultValue: value,
      })
    return value
  }
  return (
    <dl>
      {Object.entries(fields).map(([key, value]) => (
        <div key={key}>
          <dt>
            {t(`evidence.fields.${key}` as 'evidence.fields.net_sales', {
              defaultValue: key.replaceAll('_', ' '),
            })}
          </dt>
          <dd>
            <bdi>{localized(key, value)}</bdi>
          </dd>
        </div>
      ))}
    </dl>
  )
}

export function AskContributorEvidence({
  row,
  recompute,
  close,
}: {
  row: Schemas['MetricRow'] & { key: string }
  recompute: Schemas['Evidence']['recompute']
  close: () => void
}) {
  const { t } = useTranslation()
  const path = `/insights/evidence?contributor=${encodeURIComponent(row.key)}`
  const label = (key: string) =>
    t(`evidence.fields.${key}` as 'evidence.fields.net_sales', {
      defaultValue: key.replaceAll('_', ' '),
    })
  return (
    <SourceEvidence<Schemas['EvidencePage']>
      id="ask-source-records"
      context={row.label}
      path={path}
      body={recompute}
      close={close}
    >
      {(page) => (
        <>
          {JSON.stringify(
            page.rows.find(({ key }) => key === row.key)?.measures,
          ) !== JSON.stringify(row.measures) && (
            <p role="alert">{t('evidence.changed')}</p>
          )}
          {page.unavailable_reason && (
            <p role="status">{metricText(page.unavailable_reason, t)}</p>
          )}
          <ul className="brief-evidence-records">
            {page.records.map((record) => {
              const { display_number, ingredient_costs, ...fields } =
                record.values
              return (
                <li key={record.id}>
                  <strong>
                    {typeof display_number === 'number'
                      ? t('sourceEvidence.order', { number: display_number })
                      : label(page.record_kind)}
                  </strong>{' '}
                  <bdi>{record.id}</bdi>
                  <SourceFields fields={fields} timezone={page.timezone} />
                  {Array.isArray(ingredient_costs) &&
                    ingredient_costs.length > 0 && (
                      <details>
                        <summary>
                          {t('evidence.fields.ingredient_costs')}
                        </summary>
                        {ingredient_costs.map(
                          (cost: Record<string, unknown>) => (
                            <SourceFields
                              key={String(cost.stock_movement_id)}
                              fields={cost}
                              timezone={page.timezone}
                            />
                          ),
                        )}
                      </details>
                    )}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </SourceEvidence>
  )
}
