import { restaurantId } from './restaurant'
import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

type S = components['schemas']
export type Station = S['Station']
export type StationQueue = S['StationQueue']
export type TicketLine = S['TicketLine']
export type StationLoad = S['StationLoad']
export type DishAvailabilityUpdate =
  S['MarkDishUnavailable'] | S['RestoreDishAvailability']
export const getStations = () =>
  staffRequest<Station[]>(tenantPath + '/stations')
export const getQueue = (station: string, signal?: AbortSignal) =>
  staffRequest<StationQueue>(
    tenantPath + `/stations/${station}/queue`,
    'GET',
    undefined,
    signal,
  )
export const getStationLoads = (signal?: AbortSignal) =>
  staffRequest<StationLoad[]>(
    tenantPath + '/stations/load',
    'GET',
    undefined,
    signal,
  )
export const advanceLine = (
  line: string,
  status: 'preparing' | 'ready' | 'served',
) =>
  staffRequest<S['LineStatusChange']>(
    tenantPath + `/order-lines/${line}`,
    'PATCH',
    { status },
  )
export const setDefaultPrepTime = (menuItem: string, minutes: number | null) =>
  staffRequest<S['DefaultPrepTimeSet']>(
    tenantPath + `/menu-items/${menuItem}/default-prep-time`,
    'PUT',
    { minutes },
  )
export const setDishAvailability = (
  menuItem: string,
  update: DishAvailabilityUpdate,
) =>
  staffRequest<S['DishAvailability']>(
    tenantPath + `/menu-items/${menuItem}/availability`,
    'PUT',
    update,
  )
export function stationSocket(station: string) {
  const url = new URL(
    import.meta.env.VITE_API_BASE_URL || '/api/v1',
    window.location.href,
  )
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = `/ws/v1/restaurants/${restaurantId}/stations/${station}`
  url.search = ''
  url.hash = ''
  return new WebSocket(url)
}
