import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

type S = components['schemas']
export type Bill = S['Bill']
export type BillSummary = S['BillSummary']
export type DiscountReason = S['DiscountReason']
export type DiscountBody = S['DiscountCreate']

export const getBills = (signal?: AbortSignal) =>
  staffRequest<BillSummary[]>(tenantPath + '/bills', 'GET', undefined, signal)
export const getBill = (order: string, signal?: AbortSignal) =>
  staffRequest<Bill>(
    tenantPath + `/orders/${order}/bill`,
    'GET',
    undefined,
    signal,
  )
export const getDiscountReasons = () =>
  staffRequest<DiscountReason[]>(tenantPath + '/discount-reasons')
// One key per discount attempt, reused on retry, so a retry never doubles it.
export const giveDiscount = (
  order: string,
  body: DiscountBody,
  idempotencyKey: string,
) =>
  staffRequest<Bill>(
    tenantPath + `/orders/${order}/discounts`,
    'POST',
    body,
    undefined,
    { 'Idempotency-Key': idempotencyKey },
  )
