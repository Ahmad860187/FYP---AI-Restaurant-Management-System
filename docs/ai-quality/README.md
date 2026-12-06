# Official ADR-0004 Rule 6 results

The committed record of the official quality runs for the runtime AI model
([ADR-0004](../architecture/ADR-0004-runtime-ai-model.md), how to run it:
[AI quality test](../collaboration/AI_QUALITY_TEST.md)). Each run has the runner's Markdown
report and its full JSON, copied unchanged from the git-ignored `backend/quality_results/`.
The JSON has every question's choice, answer, time, tokens and cost. All figures are
synthetic. Rehearsals on stand-in data are not kept here.

| Run (UTC) | Code on main | Result | Right metric and arguments | Cost | Files |
|---|---|---|---|---|---|
| 6 Dec 2026 11:54 | [#98](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/98) (head 07ef156) | **PASS** | 40/42 (95.2%): EN 12/14, AR 14/14, Arabizi 14/14 | $0.062 | [report](rule6-official-20261206T115407Z.md), [json](rule6-official-20261206T115407Z.json) |
| 6 Dec 2026 12:43 | [#99](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/99) (head 4fef75a) | **PASS** | 42/42 (100%): EN, AR and Arabizi 14/14 each | $0.064 | [report](rule6-official-20261206T124330Z.md), [json](rule6-official-20261206T124330Z.json) |

Both runs:
- Model `claude-haiku-5-5`.
- Question set sha256 `1ae096d4ef67…` (`backend/scripts/quality_questions.json`).
- Signed in as the SCRUM-155 demo restaurant (seed 42, 29 Aug to 5 Dec 2026). The other restaurant is the seed-73 copy made by `scripts/quality_second_restaurant.py`.
- Every unsupported and adversarial question was declined.
- Zero cross-restaurant leaks, zero numbers not filled in by the server, zero changes made.

Native review of the questions: Theana reviewed them with no corrections. Ahmad relayed this on 6 Dec; the written review sheet was not filled in.

Add each later official run here, after any change of model, instructions or catalog.
