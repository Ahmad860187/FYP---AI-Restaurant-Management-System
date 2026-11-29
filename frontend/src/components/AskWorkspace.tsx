import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { askQuestion } from '../api/insights'
import type { AskAnswer } from '../api/insights'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import { ConnectionRequired } from '../connectivity'
import type en from '../i18n/locales/en.json'
import { ActionOutcomes } from './ActionOutcomes'
import { AskContributorEvidence } from './AskContributorEvidence'
import { DailySuggestions } from './DailySuggestions'
import './AskWorkspace.css'

// Shown as written, whatever the screen language: the server answers in the
// question's language (Arabizi is answered in Arabic).
const EXAMPLES = [
  { lang: 'en', text: 'How much did we sell last week?' },
  { lang: 'ar', text: 'شو أكتر طبق انباع هالشهر؟' },
  { lang: 'ar-Latn', text: 'lesh el jem3a b3na a2al?' },
  { lang: 'fr', text: 'Quelles sont nos heures les plus chargées ?' },
]
const MAX_QUESTION = 500
const comparisons = new Set(['sales_change', 'operating_change'])
type Row = NonNullable<AskAnswer['result']>['rows'][number]
type Measure = keyof typeof en.ask.measures
type Unit = keyof typeof en.ask.units

export function AskWorkspace() {
  const { t } = useTranslation()
  const [state, setState] = useState<'loading' | 'signedOut' | 'ready'>(
    'loading',
  )
  const [allowed, setAllowed] = useState(false)
  const [error, setError] = useState('')
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [answer, setAnswer] = useState<AskAnswer | null>(null)
  const [source, setSource] = useState<{
    row: Row & { key: string }
    trigger: HTMLButtonElement
  } | null>(null)
  // The question being answered, if any; aborted on session change or screen close.
  const latest = useRef<AbortController | null>(null)

  useEffect(() => {
    let generation = 0
    async function checkAccess() {
      const current = ++generation
      try {
        await restoreSession()
        if (current !== generation) return
        const rights = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (current !== generation) return
        const canRead = rights.permissions.includes('reports.read')
        setAllowed(canRead)
        if (!canRead) setError(t('ask.noPermission'))
        setState('ready')
      } catch (e) {
        if (current !== generation) return
        if (e instanceof ApiFailure && e.status === 401) setState('signedOut')
        else {
          setError(e instanceof Error ? e.message : t('ask.loadError'))
          setState('ready')
        }
      }
    }

    function sessionChanged() {
      latest.current?.abort()
      latest.current = null
      setAllowed(false)
      setQuestion('')
      setAnswer(null)
      setSource(null)
      setError('')
      setAsking(false)
      setState('loading')
      void checkAccess()
    }

    void checkAccess()
    window.addEventListener('staff-session-changed', sessionChanged)
    return () => {
      generation++
      window.removeEventListener('staff-session-changed', sessionChanged)
    }
  }, [t])

  // Cancel a pending question only when the screen closes. Not in the access effect
  // above: that one re-runs on every language switch, and cancelling there left the
  // screen stuck on "Finding the answer…" after a switch (review of #58).
  useEffect(
    () => () => {
      latest.current?.abort()
    },
    [],
  )

  async function ask(text: string) {
    const trimmed = text.trim()
    // One question at a time: the server keeps answering (and counting) a question
    // even after the browser stops waiting, so Enter must not send another.
    if (!trimmed || latest.current) return
    const controller = new AbortController()
    latest.current = controller
    setAsking(true)
    setError('')
    setAnswer(null)
    setSource(null)
    try {
      const reply = await askQuestion(trimmed, controller.signal)
      if (!controller.signal.aborted) setAnswer(reply)
    } catch (e) {
      if (controller.signal.aborted) return
      if (e instanceof ApiFailure && e.status === 401) setState('signedOut')
      else if (e instanceof ApiFailure && e.status === 403)
        setError(t('ask.noPermission'))
      else if (e instanceof ApiFailure) setError(e.message)
      else if (e instanceof ConnectionRequired)
        setError(t('ask.connectionFailed'))
      else setError(t('ask.loadError'))
    } finally {
      if (latest.current === controller) {
        latest.current = null
        setAsking(false)
      }
    }
  }

  if (state === 'loading')
    return <section className="ask-panel">{t('ask.connecting')}</section>
  if (state === 'signedOut')
    return (
      <section className="ask-panel">
        <h2>{t('ask.signInTitle')}</h2>
        <p>{t('ask.signInText')}</p>
        <a className="primary-button" href="#/staff">
          {t('ask.signInLink')}
        </a>
      </section>
    )
  const result = answer?.result
  const interpretation = result?.interpretation
  const filters = Object.entries(interpretation?.filters ?? {})
  return (
    <section className="ask-workspace" aria-label={t('ask.label')}>
      {allowed && <DailySuggestions />}
      {allowed && <ActionOutcomes />}
      {allowed && (
        <form
          className="ask-panel ask-form"
          onSubmit={(event) => {
            event.preventDefault()
            void ask(question)
          }}
        >
          <label htmlFor="ask-question">{t('ask.question')}</label>
          <p className="ask-hint">{t('ask.intro')}</p>
          {/* ADR-0004: the server removes phones and emails, not names. */}
          <p className="ask-privacy" id="ask-privacy">
            {t('ask.privacy')}
          </p>
          <textarea
            id="ask-question"
            aria-describedby="ask-privacy"
            dir="auto"
            rows={2}
            maxLength={MAX_QUESTION}
            placeholder={t('ask.placeholder')}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              // Enter asks; Shift+Enter or an Arabic/French keyboard mid-word does not.
              const composing = event.nativeEvent.isComposing
              if (event.key === 'Enter' && !event.shiftKey && !composing) {
                event.preventDefault()
                void ask(question)
              }
            }}
          />
          <button
            className="primary-button"
            disabled={asking || !question.trim()}
          >
            {asking ? t('ask.asking') : t('ask.submit')}
          </button>
          <div
            className="ask-examples"
            role="group"
            aria-label={t('ask.examples')}
          >
            {EXAMPLES.map((example) => (
              <button
                key={example.text}
                type="button"
                lang={example.lang}
                dir="auto"
                disabled={asking}
                onClick={() => {
                  setQuestion(example.text)
                  void ask(example.text)
                }}
              >
                {example.text}
              </button>
            ))}
          </div>
        </form>
      )}
      <div
        className="ask-panel ask-answer"
        aria-live="polite"
        aria-busy={asking}
      >
        {asking && <p role="status">{t('ask.asking')}</p>}
        {error && (
          <p className="ask-error" role="alert">
            {error}
          </p>
        )}
        {!asking && !error && !answer && allowed && <p>{t('ask.empty')}</p>}
        {answer && answer.status !== 'answered' && (
          <div className="ask-reason">
            <h2>
              {answer.status === 'unavailable'
                ? t('ask.unavailableTitle')
                : t('ask.notSupportedTitle')}
            </h2>
            <p>
              {answer.unavailable_reason
                ? t(`ask.unavailable.${answer.unavailable_reason}`)
                : t(
                    `ask.notSupported.${answer.not_supported_reason ?? 'not_understood'}`,
                  )}
            </p>
          </div>
        )}
        {answer && (
          <p className="ask-text" lang={answer.language} dir="auto">
            {answer.text}
          </p>
        )}
        {result?.unavailable && (
          <div className="ask-reason">
            <p>{t('ask.noData')}</p>
            <p dir="auto">{result.unavailable.message}</p>
          </div>
        )}
        {answer?.status === 'answered' && (
          <p className="ask-hint">
            {answer.worded_by === 'model'
              ? t('ask.wordedByModel')
              : t('ask.wordedByServer')}
          </p>
        )}
        {answer?.basis && (
          <section className="ask-basis" aria-labelledby="ask-basis-heading">
            <h3 id="ask-basis-heading">{t('ask.basedOn')}</h3>
            <p dir="auto">{answer.basis}</p>
            {interpretation && (
              <dl>
                <dt>{t('ask.branch')}</dt>
                <dd dir="auto">{interpretation.restaurant_name}</dd>
                <dt>{t('ask.period')}</dt>
                <dd dir="auto">{interpretation.period.description}</dd>
                {filters.length > 0 && (
                  <>
                    <dt>{t('ask.filters')}</dt>
                    <dd dir="auto">
                      {filters
                        .map(([name, value]) => `${name}: ${value}`)
                        .join(' · ')}
                    </dd>
                  </>
                )}
                {interpretation.defaults_applied.length > 0 && (
                  <>
                    <dt>{t('ask.defaults')}</dt>
                    <dd dir="auto">
                      {interpretation.defaults_applied.join(' · ')}
                    </dd>
                  </>
                )}
                {interpretation.notes.length > 0 && (
                  <>
                    <dt>{t('ask.notes')}</dt>
                    <dd dir="auto">{interpretation.notes.join(' ')}</dd>
                  </>
                )}
              </dl>
            )}
          </section>
        )}
        {!!result?.rows.length && (
          <table className="ask-rows">
            <caption>{t('ask.figures')}</caption>
            <tbody>
              {result.rows.map(({ key, label, measures }) => (
                <tr key={key ?? label}>
                  <th scope="row" dir="auto">
                    {label}
                  </th>
                  <td>
                    {measures.map((measure) => (
                      <span key={measure.name}>
                        {t(`ask.measures.${measure.name as Measure}`, {
                          defaultValue: measure.name,
                        })}{' '}
                        {/* The server's exact figure, never reformatted here. */}
                        <bdi>
                          {measure.value}{' '}
                          {t(`ask.units.${measure.unit as Unit}`, {
                            defaultValue: measure.unit,
                          })}
                        </bdi>
                      </span>
                    ))}
                    {allowed && key && comparisons.has(result.metric) && (
                      <button
                        type="button"
                        className="ask-source-link"
                        aria-label={t('ask.viewContributor', {
                          label,
                        })}
                        aria-haspopup="dialog"
                        aria-expanded={source?.row.key === key}
                        aria-controls={
                          source?.row.key === key
                            ? 'ask-source-records'
                            : undefined
                        }
                        onClick={(event) =>
                          setSource({
                            row: { label, key, measures },
                            trigger: event.currentTarget,
                          })
                        }
                      >
                        {t('evidence.view')}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {allowed && result && source && (
        <AskContributorEvidence
          row={source.row}
          recompute={result.evidence.recompute}
          close={() => {
            setSource(null)
            source.trigger.focus()
          }}
        />
      )}
    </section>
  )
}
