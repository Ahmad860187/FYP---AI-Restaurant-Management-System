import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import './StaffWorkspace.css'
import './MenuConfigurationWorkspace.css'

type Schemas = components['schemas']
type Catalog = Schemas['MenuConfiguration']
type Recipe = Schemas['RecipeConfig']
type Modifier = Schemas['ModifierConfig']
type Unit = Recipe['yield_unit']
type Mode = 'recipes' | 'modifiers'
type Row = {
  key: string
  ingredient_id?: string | null
  sub_recipe_id?: string | null
  action: 'add' | 'remove'
  quantity: string
  unit: Unit
  yield_percent: string
}
type Choice = Schemas['NamedReference'] & { unit: Unit; subRecipe: boolean }

const endpoint = tenantPath + '/menu/configuration'
const units: Unit[] = ['g', 'kg', 'ml', 'l', 'piece']
const compatibleUnits: Record<Unit, Unit[]> = {
  g: ['g', 'kg'],
  kg: ['g', 'kg'],
  ml: ['ml', 'l'],
  l: ['ml', 'l'],
  piece: ['piece'],
}
const newRow = (): Row => ({
  key: crypto.randomUUID(),
  action: 'add',
  quantity: '',
  unit: 'g',
  yield_percent: '100',
})
const refId = (row: Pick<Row, 'ingredient_id' | 'sub_recipe_id'>) =>
  row.ingredient_id || row.sub_recipe_id || ''

export function MenuConfigurationWorkspace() {
  const { t, i18n } = useTranslation()
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [mode, setMode] = useState<Mode>('recipes')
  const [selection, setSelection] = useState('')
  const [draftId, setDraftId] = useState('')
  const [load, setLoad] = useState(0)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [signInNeeded, setSignInNeeded] = useState(false)
  const [busy, setBusy] = useState(false)

  function report(failure: unknown) {
    if (!(failure instanceof ApiFailure)) return t('menuConfig.requestFailed')
    if (failure.code === 'configuration_changed') return t('menuConfig.changed')
    if (failure.status === 422 && !i18n.language.startsWith('en'))
      return t('menuConfig.invalid')
    return failure.details[0]?.message || failure.message
  }

  useEffect(() => {
    const controller = new AbortController()
    async function refresh() {
      try {
        await restoreSession()
        if (controller.signal.aborted) return
        const result = await staffRequest<Catalog>(
          endpoint,
          'GET',
          undefined,
          controller.signal,
        )
        if (!controller.signal.aborted) setCatalog(result)
      } catch (failure) {
        if (controller.signal.aborted) return
        setSignInNeeded(failure instanceof ApiFailure && failure.status === 401)
        setError(
          failure instanceof ApiFailure
            ? failure.message
            : t('menuConfig.requestFailed'),
        )
      }
    }
    void refresh()
    return () => controller.abort()
  }, [load, t])

  async function save(body: Recipe | Modifier) {
    const id = selection || draftId
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const next = await staffRequest<Catalog>(
        endpoint + '/' + mode + '/' + id,
        'PUT',
        body,
      )
      setCatalog(next)
      setSelection(id)
      setDraftId('')
      setSaved(true)
    } catch (failure) {
      setSignInNeeded(failure instanceof ApiFailure && failure.status === 401)
      setError(report(failure))
    } finally {
      setBusy(false)
    }
  }

  function choose(next: Mode, id = '') {
    setMode(next)
    setSelection(id)
    setDraftId('')
    setSaved(false)
    setError('')
  }

  const recipe =
    mode === 'recipes'
      ? catalog?.recipes.find((item) => item.id === selection)
      : undefined
  const modifier =
    mode === 'modifiers'
      ? catalog?.modifiers.find((item) => item.id === selection)
      : undefined
  const entries = catalog?.[mode] || []
  const names = new Map(catalog?.dishes.map((dish) => [dish.id, dish.name]))

  return (
    <section className="staff-card menu-configuration">
      {error && <p role="alert">{error}</p>}
      {signInNeeded && <a href="#/staff">{t('menuConfig.signIn')}</a>}
      {error && !signInNeeded && (
        <button
          type="button"
          onClick={() => {
            setError('')
            setSaved(false)
            setLoad(load + 1)
          }}
        >
          {t('menuConfig.reload')}
        </button>
      )}
      {!catalog && !error && <p role="status">{t('app.loading')}</p>}
      {catalog && !signInNeeded && (
        <>
          <fieldset
            className="menu-config-tabs"
            disabled={busy}
            aria-label={t('menuConfig.heading')}
          >
            <button
              type="button"
              aria-pressed={mode === 'recipes'}
              onClick={() => choose('recipes')}
            >
              {t('menuConfig.recipes')}
            </button>
            <button
              type="button"
              aria-pressed={mode === 'modifiers'}
              onClick={() => choose('modifiers')}
            >
              {t('menuConfig.modifiers')}
            </button>
          </fieldset>
          <div className="menu-config-picker">
            <label>
              {mode === 'recipes'
                ? t('menuConfig.chooseRecipe')
                : t('menuConfig.chooseModifier')}
              <select
                aria-label={t(
                  mode === 'recipes'
                    ? 'menuConfig.chooseRecipe'
                    : 'menuConfig.chooseModifier',
                )}
                value={selection}
                disabled={busy}
                onChange={(event) => choose(mode, event.target.value)}
              >
                <option value="">—</option>
                {entries.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                    {item.menu_item_id
                      ? ' · ' + names.get(item.menu_item_id)
                      : ''}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                choose(mode)
                setDraftId(crypto.randomUUID())
              }}
            >
              {mode === 'recipes'
                ? t('menuConfig.newRecipe')
                : t('menuConfig.newModifier')}
            </button>
          </div>
          {saved && <p role="status">{t('menuConfig.saved')}</p>}
          {(recipe || modifier || draftId) && (
            <ConfigurationForm
              key={
                recipe
                  ? recipe.id + ':' + recipe.version
                  : modifier
                    ? modifier.id + ':' + modifier.version
                    : draftId
              }
              mode={mode}
              catalog={catalog}
              recipe={recipe}
              modifier={modifier}
              busy={busy}
              save={save}
            />
          )}
        </>
      )}
    </section>
  )
}

function ConfigurationForm({
  mode,
  catalog,
  recipe,
  modifier,
  busy,
  save,
}: {
  mode: Mode
  catalog: Catalog
  recipe?: Schemas['ConfiguredRecipe']
  modifier?: Schemas['ConfiguredModifier']
  busy: boolean
  save: (body: Recipe | Modifier) => Promise<void>
}) {
  const { t, i18n } = useTranslation()
  const existing = recipe || modifier
  const [dishId, setDishId] = useState(existing?.menu_item_id || '')
  const [rows, setRows] = useState<Row[]>(() =>
    recipe
      ? recipe.components.map((item) => ({ ...newRow(), ...item }))
      : modifier
        ? modifier.effects.map((item) => ({
            ...newRow(),
            ...item,
            quantity: item.quantity ?? '',
            unit: item.unit ?? 'g',
          }))
        : [newRow()],
  )
  const isRecipe = mode === 'recipes'
  const dishRecipes = new Map(
    catalog.recipes
      .filter((item) => item.menu_item_id)
      .map((item) => [item.menu_item_id, item]),
  )
  const removeIds = new Set(dishRecipes.get(dishId)?.components.map(refId))
  const choices: Choice[] = [
    ...catalog.ingredients.map((item) => ({
      ...item,
      unit: item.base_unit,
      subRecipe: false,
    })),
    ...catalog.recipes
      .filter((item) => item.id !== recipe?.id)
      .map((item) => ({
        id: item.id,
        name: item.name,
        unit: item.yield_unit,
        subRecipe: true,
      })),
  ]
  const money = new Intl.NumberFormat(i18n.resolvedLanguage || 'en', {
    style: 'currency',
    currency: catalog.currency,
  })
  const labels = (items: string[]) =>
    items.length ? items.join(', ') : t('menuConfig.none')

  function edit(key: string, changes: Partial<Row>) {
    setRows((previous) =>
      previous.map((row) => (row.key === key ? { ...row, ...changes } : row)),
    )
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const values = {
      version: existing?.version ?? 0,
      name: String(data.get('name')),
    }
    if (isRecipe) {
      void save({
        ...values,
        menu_item_id: dishId || null,
        yield_quantity: String(data.get('yield_quantity')),
        yield_unit: data.get('yield_unit') as Unit,
        is_complete: data.has('complete'),
        components: rows.map(
          ({
            ingredient_id,
            sub_recipe_id,
            quantity,
            unit,
            yield_percent,
          }) => ({
            ingredient_id,
            sub_recipe_id,
            quantity,
            unit,
            yield_percent,
          }),
        ),
      })
    } else {
      void save({
        ...values,
        menu_item_id: dishId,
        is_active: data.has('active'),
        effects: rows.map(
          ({ ingredient_id, sub_recipe_id, action, quantity, unit }) => ({
            ingredient_id,
            sub_recipe_id,
            action,
            quantity: action === 'add' ? quantity : null,
            unit: action === 'add' ? unit : null,
          }),
        ),
      })
    }
  }

  return (
    <form onSubmit={submit}>
      {recipe && (
        <dl className="menu-config-impact">
          <div>
            <dt>{t('menuConfig.costPerUnit', { unit: recipe.yield_unit })}</dt>
            <dd>{money.format(Number(recipe.unit_cost))}</dd>
          </div>
          <div>
            <dt>{t('menuConfig.recipeAllergens')}</dt>
            <dd>{labels(recipe.allergens)}</dd>
          </div>
          {!recipe.allergens_complete && (
            <div>
              <dt>{t('menuConfig.status')}</dt>
              <dd>{t('menuConfig.draftAllergens')}</dd>
            </div>
          )}
        </dl>
      )}
      {modifier?.impact && (
        <dl className="menu-config-impact">
          <div>
            <dt>{t('menuConfig.costDelta')}</dt>
            <dd>{money.format(Number(modifier.impact.cost_delta))}</dd>
          </div>
          <div>
            <dt>{t('menuConfig.allergensAdded')}</dt>
            <dd>{labels(modifier.impact.allergens_added)}</dd>
          </div>
          <div>
            <dt>{t('menuConfig.allergensRemoved')}</dt>
            <dd>{labels(modifier.impact.allergens_removed)}</dd>
          </div>
        </dl>
      )}
      {modifier?.configuration_error && (
        <p>
          {i18n.language.startsWith('en')
            ? modifier.configuration_error
            : t('menuConfig.invalidModifier')}
        </p>
      )}
      <fieldset disabled={busy} className="menu-config-fields">
        <label>
          {t('menuConfig.name')}
          <input
            name="name"
            maxLength={isRecipe ? 200 : 100}
            defaultValue={existing?.name}
            required
          />
        </label>
        <label>
          {t('menuConfig.dish')}
          <select
            aria-label={t('menuConfig.dish')}
            value={dishId}
            onChange={(event) => setDishId(event.target.value)}
            disabled={!!existing}
            required={!isRecipe}
          >
            <option value="">
              {isRecipe ? t('menuConfig.subRecipe') : '—'}
            </option>
            {catalog.dishes
              .filter(
                (item) =>
                  item.id === dishId ||
                  (isRecipe
                    ? !dishRecipes.has(item.id)
                    : dishRecipes.has(item.id)),
              )
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
        {isRecipe && (
          <div className="menu-config-columns">
            <label>
              {t('menuConfig.batchYield')}
              <input
                type="number"
                name="yield_quantity"
                step="0.001"
                min="0.001"
                max="999999999.999"
                defaultValue={recipe?.yield_quantity || '1'}
                required
              />
            </label>
            <label>
              {t('menuConfig.unit')}
              <select
                aria-label={t('menuConfig.unit')}
                name="yield_unit"
                defaultValue={recipe?.yield_unit || 'piece'}
              >
                {units.map((unit) => (
                  <option key={unit}>{unit}</option>
                ))}
              </select>
            </label>
          </div>
        )}
        {rows.map((row, index) => {
          const removing = !isRecipe && row.action === 'remove'
          const selected = choices.find((item) => item.id === refId(row))
          // Keep invalid legacy references visible so staff can repair or retire them.
          const available = choices.filter(
            (item) =>
              !removing || removeIds.has(item.id) || item.id === selected?.id,
          )
          const rowUnits = selected ? compatibleUnits[selected.unit] : units
          return (
            <fieldset className="menu-config-line" key={row.key}>
              <legend>
                {t(isRecipe ? 'menuConfig.component' : 'menuConfig.effect', {
                  number: index + 1,
                })}
              </legend>
              {!isRecipe && (
                <label>
                  {t('menuConfig.action')}
                  <select
                    aria-label={t('menuConfig.action')}
                    value={row.action}
                    onChange={(event) =>
                      edit(row.key, {
                        action: event.target.value === 'add' ? 'add' : 'remove',
                        ingredient_id: null,
                        sub_recipe_id: null,
                      })
                    }
                  >
                    <option value="add">{t('menuConfig.add')}</option>
                    <option value="remove">{t('menuConfig.remove')}</option>
                  </select>
                </label>
              )}
              <label>
                {t('menuConfig.source')}
                <select
                  required
                  aria-label={t('menuConfig.source')}
                  value={refId(row)}
                  onChange={(event) => {
                    const choice = choices.find(
                      (item) => item.id === event.target.value,
                    )
                    edit(row.key, {
                      ingredient_id:
                        choice && !choice.subRecipe ? choice.id : null,
                      sub_recipe_id: choice?.subRecipe ? choice.id : null,
                      unit: choice?.unit || 'g',
                    })
                  }}
                >
                  <option value="">—</option>
                  {[false, true].map((subRecipe) => (
                    <optgroup
                      key={String(subRecipe)}
                      label={t(
                        subRecipe
                          ? 'menuConfig.subRecipes'
                          : 'menuConfig.ingredients',
                      )}
                    >
                      {available
                        .filter((item) => item.subRecipe === subRecipe)
                        .map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name}
                          </option>
                        ))}
                    </optgroup>
                  ))}
                </select>
              </label>
              {!removing && (
                <div className="menu-config-columns">
                  <label>
                    {t('menuConfig.quantity')}
                    <input
                      type="number"
                      step="0.001"
                      min="0.001"
                      max="999999999.999"
                      required
                      value={row.quantity}
                      onChange={(event) =>
                        edit(row.key, { quantity: event.target.value })
                      }
                    />
                  </label>
                  <label>
                    {t('menuConfig.unit')}
                    <select
                      aria-label={t('menuConfig.unit')}
                      value={row.unit}
                      onChange={(event) =>
                        edit(row.key, { unit: event.target.value as Unit })
                      }
                    >
                      {Array.from(new Set([...rowUnits, row.unit])).map(
                        (unit) => (
                          <option key={unit}>{unit}</option>
                        ),
                      )}
                    </select>
                  </label>
                  {isRecipe && (
                    <label>
                      {t('menuConfig.componentYield')}
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        max="100"
                        required
                        value={row.yield_percent}
                        onChange={(event) =>
                          edit(row.key, { yield_percent: event.target.value })
                        }
                      />
                    </label>
                  )}
                </div>
              )}
              <button
                type="button"
                aria-label={t('menuConfig.removeRow', { number: index + 1 })}
                onClick={() =>
                  setRows(rows.filter((item) => item.key !== row.key))
                }
              >
                {t('menuConfig.remove')}
              </button>
            </fieldset>
          )
        })}
        <button type="button" onClick={() => setRows([...rows, newRow()])}>
          {t(isRecipe ? 'menuConfig.addComponent' : 'menuConfig.addEffect')}
        </button>
        <label className="staff-checkbox">
          {isRecipe ? (
            <input
              type="checkbox"
              name="complete"
              defaultChecked={recipe?.is_complete}
            />
          ) : (
            <input
              type="checkbox"
              name="active"
              defaultChecked={modifier?.is_active ?? true}
            />
          )}
          {t(isRecipe ? 'menuConfig.complete' : 'menuConfig.active')}
        </label>
        <button className="primary-button" type="submit">
          {t('menuConfig.save')}
        </button>
      </fieldset>
    </form>
  )
}
