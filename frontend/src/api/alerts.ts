import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

type S = components['schemas']
export type TableAlert = S['TableAlert']
export type AlertAction = S['AlertAction']['action']
export type TableIncident = S['TableIncidentCreate']
export type ServiceAlerts = S['ServiceAlerts']

/** Judges the open tables, records new warnings once, and lists today's (SCRUM-105). */
export const getServiceAlerts = (signal?: AbortSignal) =>
  staffRequest<ServiceAlerts>(
    tenantPath + '/service-alerts',
    'GET',
    undefined,
    signal,
  )

/** One touch: what the manager did about a table warning (SCRUM-107). */
export const recordAlertAction = (alert: string, action: AlertAction) =>
  staffRequest<TableAlert>(
    tenantPath + `/service-alerts/${alert}/action`,
    'POST',
    { action },
  )

/** A staff member logs an event against the current dine-in bill. */
export const logTableIncident = (
  order: string,
  body: TableIncident,
  key: string,
) =>
  staffRequest<void>(
    tenantPath + `/orders/${order}/table-incidents`,
    'POST',
    body,
    undefined,
    { 'Idempotency-Key': key },
  )
