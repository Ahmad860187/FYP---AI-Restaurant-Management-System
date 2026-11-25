import type { components } from './schema'
import { staffRequest, tenantPath } from './staff'

export type AskAnswer = components['schemas']['AskAnswer']

// The server allows 20 s per question (ADR-0004); wait a little longer than that so a
// slow answer is not cut off by the usual 8 s connection timeout.
export const ASK_TIMEOUT_MS = 25_000

// The body is only the question: the server detects its language (Arabic, Arabizi,
// English or French) and answers in it. The restaurant comes from the session.
export const askQuestion = (question: string, signal?: AbortSignal) =>
  staffRequest<AskAnswer>(
    tenantPath + '/insights/ask',
    'POST',
    { question },
    signal,
    {},
    ASK_TIMEOUT_MS,
  )
