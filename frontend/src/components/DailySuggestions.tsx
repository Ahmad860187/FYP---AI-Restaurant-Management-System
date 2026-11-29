import { useEffect, useRef, useState } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import { decideSuggestion, getDailySuggestions } from '../api/suggestions'
import type { Suggestion, SuggestionDecision } from '../api/suggestions'
import { DailySalesOrderEvidence } from './DailySalesFindings'
import { EvidenceDrawer } from './EvidenceDrawer'
import './DailySuggestions.css'

type DailyList = Awaited<ReturnType<typeof getDailySuggestions>>

const errorMessage = {
  load: 'suggestions.loadFailed',
  save: 'suggestions.saveFailed',
  stale: 'suggestions.stale',
} as const

function suggestionTitle(suggestion: Suggestion, t: TFunction) {
  if (!suggestion.title_key) return suggestion.title
  const params = suggestion.title_params ?? {}
  const part = params.part
  const localizedPart =
    typeof part === 'string'
      ? t('suggestions.dayparts.' + part, { defaultValue: part })
      : part
  return t('suggestions.titles.' + suggestion.title_key, {
    ...params,
    part: localizedPart,
    defaultValue: suggestion.title,
  })
}

function suggestionSummary(evidence: Suggestion['evidence'], t: TFunction) {
  return evidence.summary_key
    ? t('suggestions.summaries.' + evidence.summary_key, {
        defaultValue: evidence.summary,
      })
    : evidence.summary
}

function salesEvidence(suggestion: Suggestion) {
  const metadata = suggestion.evidence.source
  const date = metadata?.business_date
  const hour = metadata?.hour
  if (
    suggestion.kind !== 'sales' ||
    typeof date !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}$/.test(date) ||
    typeof hour !== 'string' ||
    !/^(?:[0-9]|1[0-9]|2[0-3])$/.test(hour)
  )
    return null

  return { businessDate: date, hour: Number(hour) }
}

function SuggestionSnapshot({
  evidence,
}: {
  evidence: Suggestion['evidence']
}) {
  const { t } = useTranslation()
  const references = Object.entries(evidence.source ?? {}).flatMap(
    ([key, value]) =>
      key !== 'path' && key !== 'type' && typeof value === 'string'
        ? [{ key, value }]
        : [],
  )
  return (
    <>
      <p dir="auto">{suggestionSummary(evidence, t)}</p>
      <dl className="suggestion-evidence">
        {evidence.details.map(({ label, label_key, value }) => (
          <div key={label}>
            <dt dir="auto">
              {label_key
                ? t('suggestions.labels.' + label_key, { defaultValue: label })
                : label}
            </dt>
            <dd dir="auto">{value}</dd>
          </div>
        ))}
      </dl>
      {references.length > 0 && (
        <details>
          <summary>{t('suggestions.references')}</summary>
          <dl className="suggestion-evidence">
            {references.map(({ key, value }) => (
              <div key={key}>
                <dt>
                  {t('suggestions.sourceLabels.' + key, {
                    defaultValue: key.replaceAll('_', ' '),
                  })}
                </dt>
                <dd dir="auto">{value}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </>
  )
}

function SuggestionCard({
  suggestion,
  canDecide,
  busy,
  save,
  openEvidence,
}: {
  suggestion: Suggestion
  canDecide: boolean
  busy: boolean
  save: (
    decision: SuggestionDecision,
    reason?: string,
    confirmedPrice?: string,
  ) => void
  openEvidence: (trigger: HTMLButtonElement) => void
}) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const [confirming, setConfirming] = useState(false)
  const title = suggestionTitle(suggestion, t)
  const effect = suggestion.expected_effect
  const quote = suggestion.price_change

  return (
    <li className="suggestion-card">
      <h3 dir="auto">{title}</h3>
      <p>
        {t('suggestions.estimate')}{' '}
        <bdi>
          {effect.amount}{' '}
          {effect.unit === 'minutes' ? t('suggestions.minutes') : effect.unit}
        </bdi>
      </p>
      <p className="ask-hint" dir="auto">
        {suggestionSummary(suggestion.evidence, t)}
      </p>
      <button
        className="brief-evidence-link"
        type="button"
        aria-haspopup="dialog"
        aria-label={t('suggestions.evidenceFor', { title })}
        onClick={(event) => openEvidence(event.currentTarget)}
      >
        {t('evidence.view')}
      </button>
      {suggestion.decision === 'approved' && (
        <p role="status">
          {suggestion.execution_status === 'applied'
            ? t('suggestions.priceApplied')
            : t('suggestions.approved')}
        </p>
      )}
      {canDecide && suggestion.decision == null && (
        <>
          {quote && (
            <p>
              {t('suggestions.priceChange')}{' '}
              <bdi>
                {quote.current_price} → {quote.proposed_price} {quote.currency}
              </bdi>
            </p>
          )}
          {confirming && quote ? (
            <div className="suggestion-actions">
              <button
                className="primary-button"
                type="button"
                disabled={busy}
                onClick={() =>
                  save('approved', undefined, quote.proposed_price)
                }
              >
                {t('suggestions.confirmPrice')}
              </button>
              <button
                className="secondary-button"
                type="button"
                disabled={busy}
                onClick={() => setConfirming(false)}
              >
                {t('suggestions.cancel')}
              </button>
            </div>
          ) : (
            <div className="suggestion-actions">
              <button
                className="primary-button"
                type="button"
                disabled={busy}
                aria-label={t('suggestions.approveFor', { title })}
                onClick={() => {
                  if (quote) setConfirming(true)
                  else save('approved')
                }}
              >
                {t('suggestions.approve')}
              </button>
              <button
                className="secondary-button"
                type="button"
                disabled={busy}
                aria-label={t('suggestions.declineFor', { title })}
                onClick={() => save('declined', reason.trim())}
              >
                {t('suggestions.decline')}
              </button>
            </div>
          )}
          <details>
            <summary>{t('suggestions.reason')}</summary>
            <textarea
              aria-label={t('suggestions.reason')}
              className="suggestion-reason"
              dir="auto"
              maxLength={240}
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </details>
        </>
      )}
    </li>
  )
}

export function DailySuggestions() {
  const { t } = useTranslation()
  const [list, setList] = useState<DailyList | null>(null)
  const [error, setError] = useState<'load' | 'save' | 'stale' | null>(null)
  const [notice, setNotice] = useState(false)
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const [source, setSource] = useState<{
    suggestion: Suggestion
    trigger: HTMLButtonElement
  } | null>(null)

  useEffect(() => {
    let current: AbortController | undefined
    function load() {
      current?.abort()
      const request = new AbortController()
      current = request
      void getDailySuggestions(request.signal)
        .then((result) => {
          if (!request.signal.aborted) setList(result)
        })
        .catch(() => {
          if (!request.signal.aborted) setError('load')
        })
    }
    function sessionChanged() {
      pending.current?.abort()
      pending.current = null
      setList(null)
      setSource(null)
      setError(null)
      setNotice(false)
      setBusy(false)
      load()
    }
    load()
    window.addEventListener('staff-session-changed', sessionChanged)
    return () => {
      current?.abort()
      window.removeEventListener('staff-session-changed', sessionChanged)
    }
  }, [retry])

  useEffect(() => () => pending.current?.abort(), [])

  async function save(
    id: string,
    decision: SuggestionDecision,
    reason = '',
    confirmedPrice?: string,
  ) {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    setError(null)
    setNotice(false)
    setBusy(true)
    try {
      const result = await decideSuggestion(
        id,
        decision,
        reason,
        confirmedPrice,
        request.signal,
      )
      if (request.signal.aborted) return
      setList(
        (current) =>
          current && {
            ...current,
            suggestions: current.suggestions.flatMap((item) => {
              if (item.id !== id) return [item]
              return result.decision === 'declined'
                ? []
                : [{ ...item, ...result }]
            }),
          },
      )
      if (result.decision === 'declined') {
        setNotice(true)
        setRetry((value) => value + 1)
      }
      heading.current?.focus()
    } catch (failure) {
      if (request.signal.aborted) return
      if (
        failure instanceof ApiFailure &&
        failure.status === 409 &&
        (failure.code === 'suggestion_unavailable' ||
          failure.code === 'price_changed' ||
          failure.code === 'margin_recovered')
      ) {
        setList(null)
        setSource(null)
        setError('stale')
        setRetry((value) => value + 1)
        heading.current?.focus()
      } else {
        setError('save')
      }
    } finally {
      if (pending.current === request) {
        pending.current = null
        setBusy(false)
      }
    }
  }

  const suggestions = list?.suggestions.filter(
    (item) => item.decision !== 'declined',
  )
  const title = t('suggestions.heading')
  const sales = source && salesEvidence(source.suggestion)

  function closeSource() {
    setSource(null)
    source?.trigger.focus()
  }

  return (
    <section className="ask-panel" aria-labelledby="daily-suggestions-heading">
      <h2 id="daily-suggestions-heading" ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {!list && !error && <p role="status">{t('app.loading')}</p>}
      {list && (
        <p className="ask-hint">
          {t('brief.covers', {
            date: list.business_date,
            timezone: list.timezone,
          })}
        </p>
      )}
      {notice && <p role="status">{t('suggestions.declined')}</p>}
      {error && (
        <div role="alert">
          <p>{t(errorMessage[error])}</p>
          <button
            type="button"
            onClick={() => {
              setError(null)
              setRetry((value) => value + 1)
            }}
          >
            {t('suggestions.refresh')}
          </button>
        </div>
      )}
      {suggestions && suggestions.length === 0 && (
        <p>{t('suggestions.empty')}</p>
      )}
      {suggestions && suggestions.length > 0 && (
        <>
          <ul className="suggestion-list">
            {suggestions.map((suggestion) => (
              <SuggestionCard
                key={suggestion.id}
                suggestion={suggestion}
                canDecide={list?.can_decide === true}
                busy={busy}
                save={(decision, reason, confirmedPrice) =>
                  void save(suggestion.id, decision, reason, confirmedPrice)
                }
                openEvidence={(trigger) => setSource({ suggestion, trigger })}
              />
            ))}
          </ul>
        </>
      )}
      {source && sales && (
        <DailySalesOrderEvidence
          {...sales}
          snapshot={
            <SuggestionSnapshot evidence={source.suggestion.evidence} />
          }
          close={closeSource}
        />
      )}
      {source && !sales && (
        <EvidenceDrawer
          id="daily-suggestion-evidence"
          title={t('suggestions.evidence')}
          context={suggestionTitle(source.suggestion, t)}
          closeLabel={t('sourceEvidence.close')}
          onClose={closeSource}
        >
          <SuggestionSnapshot evidence={source.suggestion.evidence} />
        </EvidenceDrawer>
      )}
    </section>
  )
}
