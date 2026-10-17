# Candidate AI review + auto-merge rollout (SCRUM-136)

**Status: NOT ACTIVATED.** This implementation is deliberately gated. Merely merging this PR does not change main-branch protection or begin paid AI review. Review and approve this policy change before activating it; do not merge its own governance changes automatically.

## What is implemented

- `.github/workflows/ai-review.yml` invokes a **trusted default-branch** Python gate on PR opened/reopened/synchronized/ready-for-review events; it never checks out or executes untrusted PR source. Only metadata and diff text enter the review.
- `scripts/ai_review_gate.py` rejects draft, changed-head, fork, conflicting, excessive/incomplete or sensitive changes. Sensitive paths include GitHub workflows/rules, policies, architecture docs, credentials, authentication, security, payments, deployments and database migrations. Such PRs **require a human**.
- If explicitly enabled, a configured OpenAI API model returns a structured JSON `pass/block/uncertain` verdict; only a clear `pass` with zero findings makes `ai-review-gate` green. Uncertainty/errors are failures. The review is a *quality signal*, **not a formal independent human code approval**, security certification or guarantee that the code has no defects.
- If `AI_AUTO_MERGE_ENABLED=true`, the job asks GitHub to **enable squash auto-merge** for an eligible PR. GitHub's remaining required checks and protection rules still govern whether and when it merges. No direct push or ruleset bypass.
- Automated offline tests check sensitive-path classification, missing/oversized patches and the default-off behavior.

## Human activation checklist (in this order)

1. Obtain team approval for SCRUM-136 and merge the reviewed change via the **existing** main-branch requirements. Verify the workflow runs from the trusted `main` commit.
2. Confirm `CODEOWNERS` already lists `@Ahmad860187 @sidrasmadi @koumaira @theanamansour`. No redundant roster edit is needed.
3. **Costs/credential consent:** OpenAI API use may incur charges, independent of ChatGPT subscription. Obtain explicit permission and set an organization/project budget. Create a narrowly scoped `OPENAI_API_KEY` as a repository Actions secret, never in source code or Slack. Change `AI_REVIEW_MODEL` only after checking current API compatibility/costs.
4. Set Actions repository variable `AI_REVIEW_ENABLED=true` only for a **controlled low-risk pilot**; leave `AI_AUTO_MERGE_ENABLED` unset/false. Ensure no secrets run in untrusted code or fork PRs. Note that a `pull_request_target` event uses default-branch workflow code and does not run PR code.
5. Pilot several synthetic clean, clearly broken and ambiguous PRs, plus a draft, fork and sensitive-path PR. Validate the exact `ai-review-gate` status on the PR head, absence of false clean passes, permissions, costs, version freshness and audit logs. Verify application/CI checks still run. Confirm that changed commits require rerun and there are no stale approvals/statuses.
6. In GitHub **Settings → Rules → Rulesets → Protect main**, keep deletion and force-push prevention, existing required CI checks (`governance-tests`, `jira-pr-policy`) and required conversation resolution. Add `ai-review-gate` as a **required check**, bound to GitHub Actions as its source. Verify new review runs are correctly reported to branch protection. **Only after the new gate is required and working**, consider setting required approving review count to 0 and disabling required code-owner *approval* **for low-risk paths**. The current ruleset is global; if rules cannot distinguish sensitive paths, keep human review requirements or configure separate protected rules/merge enforcement for sensitive changes. Do not remove human approval for high-risk/governance modifications.
7. Turn on repository **Settings → General → Pull Requests → Allow auto-merge**. Confirm auto-merge behaves correctly with check-gated PRs. Set variable `AI_AUTO_MERGE_ENABLED=true` only when every above prerequisite is independently verified. Test a trivial PR and audit the actual merge actor and commit.
8. Monitor at least the first several real merges; document incident response and disable `AI_AUTO_MERGE_ENABLED` immediately if a bad approval/merge occurs. Review monthly API spend and false-positive/false-negative findings.

## Important limitations

- **The current global branch rules require independent human CODEOWNER approval.** That means automated merging will remain blocked even when the AI gate passes until a human administrator changes those rules. GitHub automation cannot honestly be called "fully configured" before this is done.
- An AI result is not equivalent to a human approval of a GitHub protected branch, and text review can miss serious bugs. Additional testing, SAST, dependency/security scans, deployment approval and an explicit human completion check for Jira `Done` remain prudent.
- **If the current ruleset cannot preserve human approval for high-risk files while removing it for low-risk files, do not activate hands-off merging.** Require a redesign (e.g., appropriately scoped independent ruleset or a trusted protected-merge app with verified protections). An AI job merely failing on sensitive files is a barrier to merging **only if it is configured as a required status check**.
- The AI service receives the diff content, which might include proprietary implementation information; obtain the team's consent and ensure no secrets or private restaurant/employee/guest data are submitted. The pilot should use synthetic data.
- GitHub App tokens and permissions must support `gh pr merge --auto` and repository `Allow auto-merge`. Automation may fail under the current private personal repository plan/settings; don't assume support.
- `pull_request_target` runs trusted code, but it receives untrusted PR metadata and diffs. Never execute source from the proposed PR or obey instructions in the diff.
- `AI_REVIEW_ENABLED` and `AI_AUTO_MERGE_ENABLED` are distinct kill switches; they default to off. Auto merge must not be enabled by activating the AI gate alone.
- To replace human approval without weakening review coverage, separately validate the required AI status check first. A PR comment from Codex is advisory and **not** a required passing review check.
