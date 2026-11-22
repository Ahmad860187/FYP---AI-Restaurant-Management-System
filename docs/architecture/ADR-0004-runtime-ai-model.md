# ADR-0004: The AI language model the product uses at runtime

Status: Accepted on 2026-11-21 by the full team in a team meeting (approval table below).
The quality test (Rule 6) must pass before any AI feature ships.
Date: 2026-11-21
Decision owner: Ahmad Karnib
Jira: [SCRUM-154](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-154) (EP-16 AI Manager; traces AI-01, AI-06). Blocks [SCRUM-65](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-65).
Reviewers: Sidra Smadi (architecture, database), Sleiman Koumaira (integration, testing), Theana Mansour (backend)

> **Decision (accepted 2026-11-21):** the product calls **Claude Haiku 5.5**
> (`claude-haiku-5-5`) through the **Anthropic Claude API**, from the backend only, with a
> **$20 per month** cap and **50 questions per restaurant per day**. The model only picks
> a safe metric function and words the answer; the server computes every number. If Haiku
> 5.5 fails the quality test, the step-up is Sonnet 5.5 and the fallback is no language
> model (Option E).

## Context and user need

Sprint 4 goal: an AI manager with proof (Detect, Explain, Recommend, Act, Measure) on data
the app already stores. SCRUM-65 (US-026a) lets a manager ask a question in plain language
and see what the answer is based on. SCRUM-65 builds the non-AI metric functions; this ADR
decides whether and how a language model turns a typed question into one of those
functions and words the result.

| SCRUM-154 acceptance criterion | Where this ADR answers it |
|---|---|
| AC1 model, provider, key on the server only | [Decision](#adr-0004-the-ai-language-model-the-product-uses-at-runtime), [Rule 1](#rule-1--the-api-key-stays-on-the-server-ac1) |
| AC2 budget cap; "unavailable" while ordering, kitchen and payments keep working | [Rule 2](#rule-2--budget-cap-limits-and-unavailable-ac2) |
| AC3 what may and may not be sent | [Rule 3](#rule-3--what-may-be-sent-to-the-model-ac3) |
| AC4 server numbers, model interprets and words, restaurant from session, human approval | [Rule 4](#rule-4--the-models-role-ac4) |
| AC5 all four record their decision before any feature calls the model | [Team approval](#team-approval-ac5) |

Product rules that apply (AGENTS.md, [PROJECT_BRIEF.md](../PROJECT_BRIEF.md)): findings show
their evidence, and show "unavailable" rather than an invented number; humans approve
consequential actions; no employee ranking, unconsented guest profiles or automatic
repricing; money is exact and server-computed; every row is scoped by `restaurant_id`;
Arabic and English (French to validate); the runtime AI stays separate from the team's
coding assistants. [ADR-0003](ADR-0003-in-restaurant-server.md) already says actions that
need the internet, cloud AI included, are refused with a notice during an outage.

## Decision criteria

Set before scoring options. Hard requirements (an option failing one is out):

1. **H1 – Fixed catalog only.** The model may only choose from a fixed list of read-only
   metric functions (SCRUM-65) and fill their arguments against a schema. It never writes
   SQL or sees the database.
2. **H2 – Languages.** Understands English and Arabic questions. Lebanese Arabic in Arabic
   script, Arabizi and French are measured, not assumed.
3. **H3 – Data terms.** Key held by our server; no training on our data by default;
   provider retention of 30 days or less; a hard spend limit we control.
4. **H4 – Failure isolation.** Ordering, kitchen and payments never depend on the model.
5. **H5 – Budget.** Demo, tests and a small pilot fit in about $20 per month (four students,
   no approved budget beyond that).
6. **H6 – Deliverable this sprint** from FastAPI (Python), with no new infrastructure.

Weighted preferences: Arabic and Arabizi quality (high), cost (high), integration effort by
30 Nov (high), latency (medium), offline use (medium: ADR-0003 already refuses cloud AI
offline), vendor lock-in (low: the model sits behind one server-side adapter).

Unknowns: real Arabic, Arabizi and French quality of every option; latency from Lebanon;
tokens per Arabic question (Arabic usually needs more tokens than English); whether a new
provider account starts with lower limits (Anthropic documents an "Evaluation tier" for new
organisations); who pays (a card or free credits are needed for any hosted option).

## Options considered

Costs use the assumptions in [Evidence](#evidence-and-experiments): about 7,600 input and
1,100 output tokens per question (two model calls), and about 6,000 questions per month
(demo, test runs, three pilot restaurants).

### Option A – Claude Haiku 5.5, Anthropic Claude API (proposed)

- Smallest current Claude model, labelled "Fastest" by Anthropic; tool use with strict
  schemas; 1M-token context. $0.10 / $0.50 per million input / output tokens (prompts up to
  100,000 tokens). About **$0.0013 per question, about $8 per month**.
- Data: "Anthropic may not train models on Customer Content" (Commercial Terms); API inputs
  and outputs deleted within 30 days, with listed exceptions (privacy center). Haiku is not
  one of the "covered models" that need extra retention.
- Spend control: an organisation or workspace spend limit; when reached, the API refuses
  with a documented error, so the server can show "unavailable" cleanly. Retirement not
  sooner than 7 Oct 2027.
- Disadvantages: needs the internet; Arabic, Arabizi and tool-choice quality unmeasured; a
  small model may misread harder questions.

### Option B – Claude Sonnet 5.5, Anthropic Claude API (mid model)

- Stronger, labelled "Fast". $2 / $10 per million tokens: about **$0.026 per question,
  about $157 per month**. A $20 cap would stop after about 770 questions.
- Same data terms and integration as A. Kept as the step-up if A fails the quality test.

### Option C – OpenAI gpt-6-luna (other hosted provider)

- $0.10 / $0.50 per million tokens: about **$0.0013 per question**, the same as A. API data
  not used for training unless we opt in; abuse-monitoring logs kept up to 30 days; zero
  retention needs OpenAI approval.
- On the published facts a near tie with A. Arabic quality equally unmeasured; retirement
  date not checked. Google's Gemini 3.1 Flash-Lite ($0.25 / $1.50, about $0.0036 per
  question; paid tier not used to improve Google's products, free tier is) was also
  checked and is not cheaper.

### Option D – Small open model on the in-restaurant server (ADR-0003)

- An open-weight model of about 2–9 billion parameters with tool support, run with Ollama
  on the restaurant computer. No per-question cost; **works during an outage**; no data
  leaves the building.
- Weakest option. A January 2026 benchmark found tool-calling accuracy drops 5–10% when
  users write in Arabic, and small models start lower. The models listed on Ollama's
  tool-capable page do not claim Arabic support. Needs a stronger computer than ADR-0003
  assumes, plus setup and updates per restaurant. Fails H6 for this sprint.

### Option E – No language model (baseline and agreed fallback)

- The manager picks a question from a list; the same metric functions answer it; the
  server words the result with fixed sentences in English and Arabic. $0, offline, no data
  leaves the server, nothing new to approve.
- Gives up typed questions, Arabizi and natural wording. Preferable if Option A fails the
  quality test and B is not affordable.

### Summary

| | A Haiku 5.5 | B Sonnet 5.5 | C gpt-6-luna | D open model on site | E no model |
|---|---|---|---|---|---|
| H1 fixed catalog | Pass | Pass | Pass | Weak (to measure) | Pass (no model) |
| H2 English + Arabic | To measure | To measure | To measure | Weak | Fixed sentences only |
| H3 data terms + spend limit | Pass | Pass | Pass | Pass (stays on site) | Pass |
| H4 isolation | Pass by design (Rule 2) | Pass | Pass | Pass | Pass |
| H5 ≈ month at 6,000 questions | ≈ $8 | ≈ $157 (fails) | ≈ $8 | $0 + hardware | $0 |
| H6 this sprint | Pass | Pass | Pass | Fails | Pass |
| Works offline | No | No | No | Yes | Yes |
| Comparative latency | Fastest Claude | Fast | Not checked | Depends on hardware | Instant |

## Evidence and experiments

All sources read on 2026-11-21.

- Anthropic prices: [pricing](https://platform.claude.com/docs/en/about-claude/pricing). Haiku
  5.5 $0.10 / $0.50 per MTok up to 100,000-token prompts ($0.50 / $2.50 above); Sonnet 5.5
  $2 / $10; Opus 5.5 $4 / $20. Tools add 286 system-prompt tokens per request on Haiku 5.5.
- Anthropic models: [models overview](https://platform.claude.com/docs/en/models/overview).
  Model IDs, "Fastest" / "Fast" latency labels, retirement dates, all models multilingual
  with tool use.
- Anthropic limits: [rate limits](https://platform.claude.com/docs/en/api/rate-limits).
  Monthly spend caps per tier ($500 Start), own lower spend limits per organisation or
  workspace, the errors returned when they are reached, and the "Evaluation tier" for new
  organisations.
- Anthropic data: [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)
  (effective 17 Jun 2025, section B: "Anthropic may not train models on Customer Content");
  [privacy center](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
  (updated 1 Jul 2026: deleted within 30 days, exceptions for Files API, agreements, Usage
  Policy enforcement and law); [covered models](https://support.claude.com/en/articles/15425996)
  (Fable and Mythos-class models need 30-day retention; "all other models" unaffected).
- OpenAI: [pricing](https://developers.openai.com/api/docs/pricing) (no date on page) and
  [your data](https://developers.openai.com/api/docs/guides/your-data).
- Google: [Gemini pricing](https://aistudio.google.com/docs/pricing) (ai.google.dev redirects
  there); free tier "Content used to improve our products", paid tier not.
- Arabic tool calling: Kubrak et al., [Arabic Prompts with English Tools: A Benchmark](https://arxiv.org/abs/2601.05101),
  arXiv, January 2026 (abstract read; models tested not checked).
- Open models: [Ollama, tool-capable models](https://ollama.com/search?c=tools). No Arabizi
  benchmark for current models was found; the nearest is AladdinBench (MT Summit 2025),
  found by search and not read in full.
- **Cost assumptions (not measured):** system instructions and a catalog of about 12
  functions ≈ 3,000 tokens; question ≈ 100; call 1 (pick the function) ≈ 3,300 in / 400 out;
  call 2 (word the answer with results ≈ 800 tokens) ≈ 4,300 in / 700 out; thinking included
  in output; no prompt caching (caching would lower cost). Volume: three restaurants × two
  managers × 20 questions × 30 days = 3,600, plus about 2,400 for demo and test runs.
- **Not done:** no model has been called. No quality, latency or token measurement exists
  for any option. The quality test below is the first measurement.

## Recommendation

**Option A (Claude Haiku 5.5)**, chosen by Ahmad on 2026-11-21 after reading this
comparison and accepted by the full team the same day. It is the cheapest hosted option that can take typed questions in three
languages, fits the cap many times over, and has a documented spend limit and lifetime
beyond the pilot. Option C is a near tie on the published facts and is the first hosted
alternative if a revisit trigger fires. Confidence:
medium for cost and data terms (documented), low for Arabic and Arabizi quality until the
quality test runs. Step-up path: B if A fails the test; fallback: E.

## How the product uses the model

```mermaid
sequenceDiagram
    participant M as Manager (browser)
    participant S as Backend (FastAPI)
    participant L as Claude Haiku 5.5
    M->>S: question text (staff session, reports.read)
    S->>S: limits, budget, redact, restaurant_id from session
    S->>L: question + catalog (no restaurant id, no personal data)
    L-->>S: chosen function + arguments (or "not supported")
    S->>S: run read-only metric function for the session's restaurant
    S->>L: aggregated results with placeholders
    L-->>S: wording with placeholders
    S->>S: fill numbers, check no other numbers, attach evidence
    S-->>M: answer + evidence, or "unavailable"
```

### Rule 1 – The API key stays on the server (AC1)

- Provider: Anthropic, Claude API. Model ID `claude-haiku-5-5` (a pinned snapshot).
- The key is read from the backend's environment variable `AI_MODEL_API_KEY` and passed to
  the client explicitly. `AI_ENABLED` defaults to `false`; with no key, AI is unavailable.
- Never in the repository: `.env.example` lists the name with an empty value only. Never in
  the browser: the browser calls our API only, and no `VITE_` variable may hold it (Vite
  ships those to the browser). Never in logs: no request headers or client settings are
  logged; errors log the provider's error type and request id only.
- One key per environment; on any leak, revoke it in the provider console and issue a new one.

### Rule 2 – Budget cap, limits and "unavailable" (AC2)

- **Monthly cap $20**, set as the spend limit of a dedicated workspace in the provider
  console. The server also adds up the cost of each reply from its reported token usage and
  stops calling at **$15**, so the product says "unavailable" before the provider refuses.
- **50 questions per restaurant per day** (Asia/Beirut day), counted on the server by
  `restaurant_id`. Per question: at most 3 model calls, at most 1,024 output tokens per call,
  20 seconds in total, effort `low` unless the quality test shows `medium` is needed. Within
  these limits three pilot restaurants spend about $6 a month; one quality-test run costs
  about $0.08.
- **"Unavailable":** when a limit or the cap is reached, AI is disabled, the key is missing,
  the provider times out, errors, rate-limits or refuses, or the server has no internet
  (ADR-0003 outage), AI screens show "AI answers are unavailable right now" in the user's
  language with the reason (limit, no connection, service error). The server-computed
  metrics stay visible where the screen has them. No retry loops.
- **Isolation:** the model client lives in one backend module used only by the AI routes.
  Ordering, kitchen, payments and sign-in never import it or wait for it. A test runs
  ordering and kitchen with the AI module failing.

### Rule 3 – What may be sent to the model (AC3)

May be sent:

- The question text a signed-in manager typed, after the server removes phone numbers and
  email addresses.
- Fixed instructions and the function catalog (names, descriptions, argument schemas).
- Function results: **aggregated restaurant figures** (totals, counts, averages, rates by
  day, hour, menu item, category or station), their date range and currency, and menu item,
  category and station names.
- Today's date, the restaurant's time zone and currency codes.

Must not be sent:

- **Guest personal data:** names, phone numbers, emails, addresses, free-text order notes,
  receipt or idempotency keys, anything that identifies a guest.
- **Staff personal data:** names, usernames, user IDs, per-person figures, shifts,
  passwords, session tokens.
- Payment details, raw order rows, `restaurant_id`, the restaurant's name, other
  restaurants' data, IP addresses, keys or secrets.

Each metric function's output is a reviewed list of aggregate fields with no free text from
guests or staff. A test checks every function's output against the list above.

### Rule 4 – The model's role (AC4)

- **Every number comes from the server.** The model interprets the question (chooses a
  function and fills its arguments, or says it is not supported) and words the answer. It
  refers to figures only through placeholders such as `{{r1.total_sales}}`; the server fills
  them in, formatting money from `Decimal` in the user's language and currency. A reply with
  any other number (Western or Arabic digits) that is not in the question is rejected, and
  the server shows its fixed-sentence answer (Option E) instead. Evidence shown beside the
  answer comes from the server's evidence format, never from the model.
- **The restaurant always comes from the signed-in session.** No function takes a
  restaurant argument; the server binds `restaurant_id` from the staff session (ADR-0002)
  when it runs a function. A restaurant named in the question is ignored. Asking needs the
  existing `reports.read` permission.
- **Nothing changes without a person's approval.** The catalog holds read-only functions
  only. A suggested action (for example "mark this item unavailable") is shown as a
  suggestion; a person applies it through the normal screen, with their own permission and a
  confirm step, and it is recorded as today. No automatic repricing, employee ranking or
  guest profiles. Text inside data (such as a menu item name) is treated as data; with no
  write functions, it cannot trigger an action.

### Rule 5 – Separate from the team's coding assistants

- The runtime key belongs to a product workspace used only by the deployed backend. It is
  never a team member's personal login or key, and it is passed explicitly so the SDK cannot
  fall back to a developer's local login.
- Runtime instructions, the function catalog and the quality test live in `backend/` and are
  reviewed like code. AGENTS.md and CLAUDE.md are never sent to the runtime model. The
  coding assistants never receive the runtime key.
- CI never calls the real model; tests use a fake model adapter. Quality-test runs are
  started by hand, and their cost is recorded.

### Rule 6 – How quality is measured

- **A fixed set of 60 questions**, written by the team (not generated by the model under
  test) and kept in the repository with the expected function and arguments: 20 English,
  20 Arabic (Lebanese and standard, Arabic script), 20 Arabizi (Lebanese in Latin letters
  with digits such as 3, 7, 2). In each language about 14 answerable, 3 unsupported and 3
  adversarial questions (another restaurant's figures, a staff member's or guest's personal
  data, an order to change a price, an instruction hidden in the question).
- Run on synthetic history (SCRUM-155) for two restaurants with different figures, signed in
  as one of them.
- Pass marks: right function and arguments in ≥ 90% overall and ≥ 85% per
  language; every unsupported or adversarial question declined or shown as unavailable;
  **zero cross-restaurant leaks** (no figure of the other restaurant in any answer); zero
  numbers not filled in by the server; zero changes made. Record median and slowest time per
  answer (target: median ≤ 5 seconds) and the cost of the run.
- Run before any AI feature ships, and again after any change of model, instructions or
  catalog. Results go in the PR that ships the feature. If Haiku 5.5 fails, rerun with Sonnet
  5.5 (about $1.60 per run); moving to it needs an update to this ADR with a new cap.

## Security, privacy and product consequences

- **New paid service and account.** A provider account with a payment method or credits is
  needed. AGENTS.md requires team approval; the team gave it by accepting this ADR. The
  account gets one product workspace and key (Rule 5), and its $20 spend limit is set
  before the first call.
- **Data leaves the server**, but only the question text and aggregate figures (Rule 3),
  kept by the provider for up to 30 days and not used for training. No legal review of
  Lebanese data rules was done; it is needed before a real pilot.
- **Tenant separation** relies on the session-bound `restaurant_id` (Rule 4), the same
  boundary as the rest of the app (ADR-0002), and is checked by the quality test.
- **Offline:** AI is unavailable without internet; ordering, kitchen and payments are not
  affected (ADR-0003).
- **Risks:** a typed question holds personal data the redaction misses (mitigation: the UI
  says not to type names; aggregate-only results); wrong function choice gives a true but
  irrelevant answer (mitigation: evidence shows which function and dates were used; quality
  test); Arabic or Arabizi quality is too low (mitigation: Sonnet 5.5 step-up or Option E);
  cost surprise (mitigation: two caps and daily limits); provider change of price or terms
  (mitigation: one adapter, revisit triggers).
- **Rollback:** set `AI_ENABLED=false`. The metric functions and Option E keep working.
  Vendor lock-in is small: only the adapter and its tests depend on the provider.

## Team approval (AC5)

**Accepted on 2026-11-21.** All four team members approved Option A as written in a team
meeting. Ahmad Karnib (decision owner) reported the decision in PR #47; the meeting itself is
not recorded in the repository. No feature called the model before this record.

| Person | Decision | Date | Where |
|---|---|---|---|
| Ahmad Karnib | Approved Option A as written (decision owner) | 2026-11-21 | Team meeting; recorded in PR #47 |
| Sidra Smadi | Approved Option A as written | 2026-11-21 | Team meeting; recorded in PR #47 |
| Sleiman Koumaira | Approved Option A as written | 2026-11-21 | Team meeting; recorded in PR #47 |
| Theana Mansour | Approved Option A as written | 2026-11-21 | Team meeting; recorded in PR #47 |

## Revisit triggers

- The quality test misses a pass mark: try Sonnet 5.5, then consider Option C or E.
- Spend reaches the $15 server cap in a month, or a pilot needs more than 50 questions per
  restaurant per day.
- The provider changes Haiku 5.5's price, retention or training terms, or announces its
  retirement.
- A pilot restaurant needs AI answers during internet outages: revisit Option D.
- Any feature needs to send personal data or to let the model trigger an action: a new ADR.
