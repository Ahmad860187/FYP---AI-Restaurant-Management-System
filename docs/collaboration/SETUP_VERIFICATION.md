# Setup verification — October 17, 2026

> Historical record, 17 Oct 2026. Verify current settings and access before relying on these observations.

Task: [SCRUM-134](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-134). These are dated observations from the repository owner's authorized setup session. Recheck live sources before relying on them. This record grants no additional permissions and does not approve architecture or workflow proposals.

## Repository and local setup

- Verified the private repository identity as `Ahmad860187/FYP---AI-Restaurant-Management-System`, default branch `main`.
- Audited main revision `d6cb9a7788c26804c0f06fec3f0229856eb12213`, the merged collaboration foundation. Its tree contains governance, research documentation and tests, without a merged application implementation or Accepted application-stack ADR.
- GitHub CLI browser authentication completed as `Ahmad860187`; `gh auth status` reported the OS keyring and HTTPS Git protocol, and `gh api user --jq .login` returned the expected login.
- Cloned into the owner's initially empty local FYP directory, verified origin and a clean main checkout, then created the dedicated `docs/SCRUM-134-project-context` branch. No credentials were copied into the repository.
- The Windows Python launcher reported no installed interpreter. The available Codex-bundled Python reported 3.12.14; validation results belong in the setup PR. This does not establish an application-runtime choice.

## Collaborator permissions

The live GitHub collaborator-permission lookup returned:

- Ahmad / `Ahmad860187`: admin.
- Sidra / `sidrasmadi`: write.
- Sleiman / `koumaira`: write.
- Theana / `theanamansour`: write.

Theana's earlier pending-invitation text is stale. This documentation PR reconciles the roster, agent/contributor guidance and CODEOWNERS. Membership and Jira ownership can change; these observations do not reassign work.

## Main-branch rules

The [Protect main ruleset](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/rules/25236854) was active and targeted the default branch. The authenticated command below returned its effective rules for main:

```text
gh api repos/Ahmad860187/FYP---AI-Restaurant-Management-System/rules/branches/main
```

Observed configuration:

- Branch deletion and non-fast-forward updates are blocked.
- Pull requests require one approval and code-owner review.
- New commits dismiss stale approvals; review threads must be resolved.
- `governance-tests` and `jira-pr-policy` are required checks, associated with GitHub Actions.
- The ruleset has no bypass actors; its detail response reported that the current user could never bypass it.
- Requiring branches to be up to date and requiring approval of the most recent push are disabled. Stale-approval dismissal is enabled. These are distinct settings.

No branch rule was changed, and no deliberately rejected push or merge was attempted. The connector could not read classic branch-protection details (403), but the ruleset detail and authenticated effective-rules endpoint were readable. This record reports the returned configuration, not a claim about every possible merge path or application test.

## Jira and GitHub

- The Jira integration could read the correct site, current user's identity, SCRUM tasks and acceptance criteria. Creating and rereading SCRUM-134 verified a permitted write without changing existing issues or sprint scope.
- SCRUM-133's Development field reported one OPEN GitHub PR association with no cached summary errors. The field was marked stale; this is evidence that development linking exists, not proof that every event is current.
- PR #4 remained open and unmerged at the check. Its routine Jira-transition and sprint-planning permissions were not activated by this setup.
- The full original Product Vision report and stakeholder prototype were absent from the audited main tree. Their location and detailed requirements still need the team's original sources when relevant.

## Slack and existing notifications

- Verified workspace FYP--Resto (`T0C9C58HJCF`) and public channel #all-fyp-resto (`C0C9X7961TN`) through the selected FYP connection. Read channel history successfully. The separate nsquared connection was preserved.
- Channel history contained a GitHub subscription confirmation on October 16 at 15:19 EEST for this repository's `pulls`, `reviews` and pull-request workflows targeting the default branch.
- Observed successful notifications for [Governance foundation #8](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/actions/runs/39034697750) on October 17 at 15:59 EEST and [Application foundation #1](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/actions/runs/38992858090) at 04:55 EEST.
- Channel history contained Jira project-connection setup messages, task summaries, and the SCRUM-133 creation notification on October 17 at 15:49 EEST.
- After Ahmad explicitly requested Slack updates, Codex posted the [PR review summary](https://fyp--resto.slack.com/archives/C0C9X7961TN/p1792261238047089) on October 17 at 21:20 EEST. The send operation returned that message link, verifying assistant write access through the selected FYP connection. His scoped standing authorization is recorded in [shared project context](PROJECT_CONTEXT.md#ahmads-slack-updates).
- No subscription was changed or notification destination added. Existing integration-generated notifications may occur as a result of the authorized setup task and PR.

This confirms observed reads, the authorized assistant post and notification delivery. It does not establish every configured Jira event filter or automatic Jira transitions. Notifications do not start a development assistant or synchronize its memory.

## Remaining human decisions

- Independent review and merge of the setup PR; human acceptance of SCRUM-134.
- Architecture review and explicit decision for ADR-0001 / PR #2; the draft skeleton in PR #3 does not establish acceptance.
- Review and merge decision for PR #4 / SCRUM-133 before using its proposed permissions.
- Confirm original report/prototype locations and any requested changes to notification filters through the existing human approval process.
