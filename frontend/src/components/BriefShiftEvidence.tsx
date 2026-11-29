import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { EvidenceDrawer } from './EvidenceDrawer'
import { OrderSourceLabel } from './PrepSourceEvidence'
import { SourceEvidence } from './SourceEvidence'
import { TableAlertDetail } from './TableAlertCard'

type S = components['schemas']
type Part = S['PrepEvidence']['part']
export type PreviousRecord = S['BriefTableAlert'] | S['BriefServiceNote']
const actionLabels = {
  serve_ready: 'alerts.suggest.serve_ready',
  check_station: 'alerts.suggest.check_station',
  check_guest: 'alerts.suggest.check_guest',
  confirm_remake: 'alerts.suggest.confirm_remake',
  other: 'alerts.handledOtherwise',
} as const

export function PreviousWarning({
  record,
  timezone,
}: {
  record: S['BriefTableAlert']
  timezone: string
}) {
  const { t, i18n } = useTranslation()
  const words = { item: record.item_name, station: record.station_name }
  return (
    <>
      <p>
        <strong>{t('alerts.tableTitle', { table: record.table_label })}</strong>{' '}
        <TableAlertDetail alert={record} />
      </p>
      {record.action && record.acted_at && (
        <p>
          {t('alerts.recorded', {
            action: t(actionLabels[record.action], words),
            time: new Date(record.acted_at).toLocaleTimeString(i18n.language, {
              timeZone: timezone,
              hour: '2-digit',
              minute: '2-digit',
            }),
          })}
        </p>
      )}
    </>
  )
}

export function BriefDemandEvidence({
  plan,
  part,
  close,
}: {
  plan: S['PrepPlan']
  part: Part
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const day = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'medium',
    timeZone: 'UTC',
  })
  const original = plan.demand?.[part]
  const query = new URLSearchParams({
    business_date: plan.business_date,
    part,
    as_of: plan.today,
  })
  return (
    <SourceEvidence<S['DemandEvidence']>
      id="brief-demand-records"
      context={
        t(`prep.${part}`) + ' · ' + day.format(new Date(plan.business_date))
      }
      path={`/insights/brief/demand-evidence?${query}`}
      close={close}
    >
      {(page) => {
        const estimate = page.estimate
        const history = Object.entries(estimate?.orders_by_date ?? {})
        const changed =
          estimate?.expected_orders !== original?.expected_orders ||
          history.length !==
            Object.keys(original?.orders_by_date ?? {}).length ||
          history.some(
            ([date, count]) => original?.orders_by_date[date] !== count,
          )
        return (
          <>
            {changed && <p role="alert">{t('brief.evidenceChanged')}</p>}
            <p>{t('brief.forecastMethod')}</p>
            {estimate ? (
              <>
                <p>{t('brief.orders', { count: estimate.expected_orders })}</p>
                <dl>
                  {history.map(([date, count]) => (
                    <div key={date}>
                      <dt>{day.format(new Date(date))}</dt>
                      <dd>{t('brief.orders', { count })}</dd>
                    </div>
                  ))}
                </dl>
                <ul className="brief-evidence-records">
                  {page.records.map((order) => (
                    <li key={order.id}>
                      <OrderSourceLabel
                        order={order}
                        timezone={page.timezone}
                      />
                    </li>
                  ))}
                </ul>
              </>
            ) : page.sample_days < page.minimum_sample_days ? (
              <p>
                {t('prep.needHistory', {
                  available: page.sample_days,
                  needed: page.minimum_sample_days,
                })}
              </p>
            ) : (
              <p>{t('brief.forecastUnavailable')}</p>
            )}
          </>
        )
      }}
    </SourceEvidence>
  )
}

export function BriefPreviousEvidence({
  shift,
  record,
  timezone,
  close,
}: {
  shift: S['BriefShift']
  record: PreviousRecord
  timezone: string
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const format = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: timezone,
  })
  const time = (instant: string) => format.format(new Date(instant))
  return (
    <EvidenceDrawer
      id="brief-shift-records"
      title={t('evidence.records')}
      context={t('brief.problems')}
      closeLabel={t('brief.closeEvidence')}
      onClose={close}
      className="brief-evidence"
    >
      <p>
        {t('sourceEvidence.plannedInterval')} ·{' '}
        {t('sourceEvidence.interval', {
          start: time(shift.starts_at),
          end: time(shift.ends_at),
        })}
      </p>
      <p>
        {t('brief.alertRecord', {
          id: record.id,
          time: time(record.detected_at),
        })}
      </p>
      {'order' in record ? (
        <>
          <PreviousWarning record={record} timezone={timezone} />
          <p>
            <OrderSourceLabel order={record.order} timezone={timezone} />
          </p>
          {record.order_item_id && (
            <>
              <p>{t('brief.alertOrderLine', { id: record.order_item_id })}</p>
              <p>{t('brief.alertUsualBasis')}</p>
            </>
          )}
          {record.incident_id && (
            <p>{t('brief.alertIncident', { id: record.incident_id })}</p>
          )}
        </>
      ) : (
        <>
          <p>
            {t('alerts.serviceSlowDetail', {
              slow: record.slow_tables,
              open: record.open_tables,
            })}
          </p>
          <p>{t('brief.slowNoteBasis')}</p>
        </>
      )}
    </EvidenceDrawer>
  )
}
