# Source traceability and unresolved naming discrepancies

Original baseline: team Product Vision and Market Analysis, September 2026, 59 pages. Jira project: SCRUM. These contain preliminary scope and historic story identifiers. **Do not silently repair identifiers, rename stories or override Jira** without team approval.

Examples that require reconciliation:
- Original PDF feature register uses OP-03 for Table and Floor Management and OP-04 for Kitchen Management. Jira's epic "EP-03 — Kitchen" currently says "Features: OP-03." Verify whether Jira epic numbers and PDF feature IDs were conflated.
- Original PDF uses DF-01 for Guest Experience Recovery and DF-04 for Migration Copilot. Jira's "EP-09 — Migration Copilot" currently labels its feature DF-01; this does not match the original PDF.
- The PDF describes candidate differentiators, while Jira has a larger working backlog. Neither automatically establishes the approved MVP or completed functionality.

Resolution procedure: create a traceability table in an approved task/ADR, link exact source sections and Jira issues, propose corrections, agree on a team decision, and then update source-of-truth documents together. Preserve historic references.

For SCRUM-126 onward, record exact ticket keys and acceptance criteria; do not infer implementation from "To Do" stories.
