import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import { staffRequest, tenantPath } from '../api/staff'
import { EvidenceDrawer } from './EvidenceDrawer'

type Page = { record_count: number; next_offset: number | null }
const pageSize = 50

function errorMessage(failure: unknown) {
  if (failure instanceof ApiFailure) {
    if (failure.status === 401) return 'evidence.signinRequired'
    if (failure.status === 403) return 'evidence.permission'
    if (failure.code === 'evidence_period_too_long') return 'evidence.limit'
    if (failure.code === 'evidence_contributor_unknown')
      return 'evidence.changed'
  }
  return 'evidence.failure'
}

export function SourceEvidence<T extends Page>({
  id,
  context,
  path,
  body,
  close,
  children,
}: {
  id: string
  context: string
  path: string
  body?: Record<string, unknown>
  close: () => void
  children: (page: T) => ReactNode
}) {
  const { t } = useTranslation()
  const [offset, setOffset] = useState(0)
  const [retry, setRetry] = useState(0)
  const [page, setPage] = useState<T | null>(null)
  const [error, setError] = useState<ReturnType<typeof errorMessage> | null>(
    null,
  )
  const [busy, setBusy] = useState(true)

  useEffect(() => {
    const controller = new AbortController()
    staffRequest<T>(
      `${tenantPath}${path}&offset=${offset}&limit=${pageSize}`,
      body ? 'POST' : 'GET',
      body,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) setPage(result)
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(failure))
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false)
      })
    return () => controller.abort()
  }, [path, body, offset, retry])

  function prepare() {
    setPage(null)
    setError(null)
    setBusy(true)
  }

  return (
    <EvidenceDrawer
      id={id}
      context={context}
      title={t('evidence.records')}
      onClose={close}
      closeLabel={t('sourceEvidence.close')}
      busy={busy}
      className="brief-evidence"
    >
      <p>{t('evidence.current')}</p>
      {busy && <p role="status">{t('app.loading')}</p>}
      {error && (
        <p role="alert">
          {t(error)}{' '}
          <button
            onClick={() => {
              prepare()
              setRetry((value) => value + 1)
            }}
          >
            {t('evidence.retry')}
          </button>
        </p>
      )}
      {page && !busy && !error && (
        <>
          <p>{t('evidence.total', { count: page.record_count })}</p>
          {children(page)}
          {page.record_count === 0 && (
            <p role="status">{t('evidence.empty')}</p>
          )}
          {(offset > 0 || page.next_offset !== null) && (
            <>
              <button
                disabled={offset === 0}
                onClick={() => {
                  prepare()
                  setOffset(Math.max(0, offset - pageSize))
                }}
              >
                {t('evidence.previous')}
              </button>
              <button
                disabled={page.next_offset === null}
                onClick={() => {
                  if (page.next_offset === null) return
                  prepare()
                  setOffset(page.next_offset)
                }}
              >
                {t('evidence.next')}
              </button>
            </>
          )}
        </>
      )}
    </EvidenceDrawer>
  )
}
