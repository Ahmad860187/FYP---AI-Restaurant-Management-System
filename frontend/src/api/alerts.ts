import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

type S = components['schemas']
export type TableAlert = S['TableAlert']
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
export const recordAlertAction = (
  alert: string,
  action: 'serve_ready' | 'check_station' | 'other',
) =>
  staffRequest<TableAlert>(
    tenantPath + `/service-alerts/${alert}/action`,
    'POST',
    { action },
  )
