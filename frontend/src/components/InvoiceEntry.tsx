import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'

type Schemas = components['schemas']
type Confirmation = Schemas['InvoiceConfirmation']
type InvoiceReview = {
  body: Confirmation
  costs: Schemas['InvoiceCostPreview'][]
}
type Line = Schemas['InvoiceLineInput'] & { row: number }
type Unit = Line['unit']
const units: Record<string, Unit[]> = {
  g: ['g', 'kg'],
  ml: ['ml', 'l'],
  piece: ['piece'],
}
const path = tenantPath + '/supplier-invoices'
const errorKeys = {
  future_invoice_date: 'invoice.errors.futureDate',
  idempotency_key_reused: 'invoice.errors.retryConflict',
  ingredient_not_found: 'invoice.errors.ingredientMissing',
  invoice_already_confirmed: 'invoice.errors.alreadyConfirmed',
  invoice_cost_unavailable: 'invoice.errors.costUnavailable',
  invoice_currency: 'invoice.errors.currency',
  invoice_unit: 'invoice.errors.incompatibleUnit',
  older_invoice: 'invoice.errors.olderInvoice',
} as const
const blank = (row: number): Line => ({
  row,
  ingredient_id: '',
  unit: 'piece',
  quantity: '',
  unit_cost: '',
})

export function InvoiceEntry() {
  const { t } = useTranslation()
  const [started, setStarted] = useState(false)
  return (
    <details
      className="staff-card invoice-entry"
      onToggle={(event) => {
        if (event.currentTarget.open) setStarted(true)
      }}
    >
      <summary>{t('invoice.heading')}</summary>
      {started && <InvoiceForm />}
    </details>
  )
}

function InvoiceForm() {
  const { t } = useTranslation()
  const [catalog, setCatalog] = useState<Schemas['InvoiceIngredients'] | null>(
    null,
  )
  const [lines, setLines] = useState([blank(0)])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [reload, setReload] = useState(0)
  const [review, setReview] = useState<InvoiceReview | null>(null)
  const entry = useRef<HTMLFormElement>(null)
  const nextRow = useRef(1)
  const attempt = useRef<{ body: string; key: string } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    staffRequest<Schemas['InvoiceIngredients']>(
      path + '/ingredients',
      'GET',
      undefined,
      controller.signal,
    )
      .then((next) => {
        if (!controller.signal.aborted) setCatalog(next)
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(String(failure))
      })
    return () => controller.abort()
  }, [reload])

  function edit(row: number, changes: Partial<Schemas['InvoiceLineInput']>) {
    setLines((items) =>
      items.map((line) => (line.row === row ? { ...line, ...changes } : line)),
    )
  }

  function showFailure(failure: unknown) {
    if (
      failure instanceof ApiFailure &&
      Object.hasOwn(errorKeys, failure.code)
    ) {
      setError(t(errorKeys[failure.code as keyof typeof errorKeys]))
      return
    }
    setError(failure instanceof Error ? failure.message : t('invoice.error'))
  }

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!catalog || busy) return
    const fields = new FormData(event.currentTarget)
    setError('')
    setSaved('')
    const body: Confirmation = {
      supplier: String(fields.get('supplier')).trim(),
      supplier_reference:
        String(fields.get('supplier_reference')).trim() || null,
      invoice_date: String(fields.get('invoice_date')),
      currency: catalog.currency,
      lines: lines.map(({ ingredient_id, unit, quantity, unit_cost }) => ({
        ingredient_id,
        unit,
        quantity,
        unit_cost,
      })),
    }
    setBusy(true)
    try {
      const preview = await staffRequest<Schemas['InvoicePreview']>(
        path + '/preview',
        'POST',
        body,
      )
      setReview({ body, costs: preview.lines })
    } catch (failure) {
      showFailure(failure)
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    if (!review || busy) return
    const serialized = JSON.stringify(review.body)
    if (attempt.current?.body !== serialized) {
      attempt.current = { body: serialized, key: crypto.randomUUID() }
    }
    setBusy(true)
    setError('')
    setSaved('')
    try {
      const invoice = await staffRequest<Schemas['InvoiceReceipt']>(
        path,
        'POST',
        review.body,
        undefined,
        { 'Idempotency-Key': attempt.current.key },
      )
      entry.current?.reset()
      setLines([blank(nextRow.current++)])
      setSaved(invoice.id)
      setReview(null)
      attempt.current = null
    } catch (failure) {
      showFailure(failure)
    } finally {
      setBusy(false)
    }
  }

  if (!catalog) {
    return error ? (
      <>
        <p role="alert">{error}</p>
        <button
          onClick={() => {
            setError('')
            setReload((value) => value + 1)
          }}
        >
          {t('evidence.retry')}
        </button>
      </>
    ) : (
      <p role="status">{t('app.loading')}</p>
    )
  }
  if (!catalog.ingredients.length) return <p>{t('invoice.noIngredients')}</p>

  return (
    <form ref={entry} onSubmit={prepare} aria-busy={busy}>
      <p>{t('invoice.confirmHelp', { currency: catalog.currency })}</p>
      <fieldset disabled={busy || review !== null}>
        <label>
          {t('invoice.supplier')}
          <input name="supplier" required maxLength={200} disabled={busy} />
        </label>
        <label>
          {t('invoice.reference')}
          <input name="supplier_reference" maxLength={100} />
        </label>
        <label>
          {t('invoice.date')}
          <input name="invoice_date" type="date" required disabled={busy} />
        </label>
        {lines.map((line) => {
          const item = catalog.ingredients.find(
            (ingredient) => ingredient.id === line.ingredient_id,
          )
          const validUnits = units[item?.base_unit ?? ''] ?? []
          return (
            <fieldset key={line.row} disabled={busy}>
              <legend>{t('invoice.line')}</legend>
              <label>
                {t('invoice.ingredient')}
                <select
                  required
                  aria-label={t('invoice.ingredient')}
                  value={line.ingredient_id}
                  onChange={(event) => {
                    const id = event.target.value
                    const base = catalog.ingredients.find((x) => x.id === id)
                    edit(line.row, {
                      ingredient_id: id,
                      unit: units[base?.base_unit ?? '']?.[0] ?? 'piece',
                    })
                  }}
                >
                  <option value="">{t('invoice.chooseIngredient')}</option>
                  {catalog.ingredients.map((ingredient) => (
                    <option key={ingredient.id} value={ingredient.id}>
                      {ingredient.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('invoice.unit')}
                <select
                  disabled={!item}
                  aria-label={t('invoice.unit')}
                  value={line.unit}
                  onChange={(event) =>
                    edit(line.row, { unit: event.target.value as Unit })
                  }
                >
                  {validUnits.map((unit) => (
                    <option key={unit} value={unit}>
                      {t(`invoice.units.${unit}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('invoice.quantity')}
                <input
                  type="number"
                  min="0.001"
                  step="0.001"
                  required
                  value={line.quantity}
                  onChange={(event) =>
                    edit(line.row, { quantity: event.target.value })
                  }
                />
              </label>
              <label>
                {t('invoice.unitCost', { currency: catalog.currency })}
                <input
                  type="number"
                  min="0"
                  step="0.000001"
                  required
                  value={line.unit_cost}
                  onChange={(event) =>
                    edit(line.row, { unit_cost: event.target.value })
                  }
                />
              </label>
              {lines.length > 1 && (
                <button
                  type="button"
                  onClick={() =>
                    setLines((items) => items.filter((x) => x.row !== line.row))
                  }
                >
                  {t('invoice.removeLine')}
                </button>
              )}
            </fieldset>
          )
        })}
        <div>
          <button
            type="button"
            disabled={busy || lines.length >= 100}
            onClick={() => {
              const row = blank(nextRow.current++)
              setLines((items) => [...items, row])
            }}
          >
            {t('invoice.addLine')}
          </button>{' '}
          <button className="primary-button" disabled={busy}>
            {t('invoice.review')}
          </button>
        </div>
      </fieldset>
      {review && (
        <section aria-label={t('invoice.review')}>
          <h3>{t('invoice.review')}</h3>
          <p>{t('invoice.reviewWarning')}</p>
          <p>
            {[
              review.body.supplier,
              review.body.supplier_reference,
              review.body.invoice_date,
            ]
              .filter(Boolean)
              .join(' · ')}
          </p>
          <ul>
            {review.body.lines.map((line, index) => {
              const cost = review.costs[index]
              const unit = t(`invoice.units.${line.unit}`)
              return (
                <li key={line.ingredient_id}>
                  {
                    catalog.ingredients.find(
                      (item) => item.id === line.ingredient_id,
                    )?.name
                  }
                  {' · '}
                  {line.quantity} {unit}
                  {' · '}
                  {t('invoice.reviewRate', {
                    amount: line.unit_cost,
                    currency: review.body.currency,
                    unit,
                  })}
                  <p>
                    {t('invoice.costComparison', {
                      current: cost.current_base_unit_cost,
                      proposed: cost.new_base_unit_cost,
                      currency: review.body.currency,
                      unit: t(`invoice.units.${cost.base_unit}`),
                    })}
                  </p>
                  {cost.large_increase && (
                    <p role="status">{t('invoice.largeIncrease')}</p>
                  )}
                </li>
              )
            })}
          </ul>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setReview(null)
              setError('')
            }}
          >
            {t('invoice.edit')}
          </button>{' '}
          <button
            type="button"
            className="primary-button"
            disabled={busy}
            onClick={() => void confirm()}
          >
            {t('invoice.confirm')}
          </button>
        </section>
      )}
      {saved && <p role="status">{t('invoice.saved', { id: saved })}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  )
}
