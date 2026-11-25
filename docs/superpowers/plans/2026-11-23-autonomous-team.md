# Autonomous Testing Team Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or scoped independent parallel work for this authorized extension. Steps use checkbox syntax for tracking.

**Goal:** All six DWs discover work, process it, and confirm a bounded handoff to a colleague or person without a command per task.

**Architecture:** Preserve the existing Codex consumer, GitHub discovery, source guards, and durable outbox. Add structured professional decisions, project routing policy, shared provenance, generic publication and a receipt/inbox ledger.

**Tech Stack:** Python, SQLite, FastAPI, Codex CLI, native gh CLI, vanilla JS.

**Spec:** `docs/superpowers/specs/2026-11-23-autonomous-team-design.md`

## Global Constraints

- Codex CLI is the only AI backend; repo/framework are per project.
- Do not mark peer review as human approval or claim script execution.
- Validate live grants, root source and identities before effects and finalization.
- Preserve T02 outbox recovery and source fingerprint regressions.
- No live repository is configured. External effects must be verified with fakes.

## Review Focus

- An edited/closed root source invalidates multihop descendants before further effects.
- A missing/paused recipient does not lose a delivery or claim human acceptance.
- Model ambiguity cannot bypass test approval or select arbitrary recipients.
- Configured cycles and repeated monitoring terminate without duplicate effects.
- Remote confirmed effects survive a restart/local failure without republishing.

## Task 1 — Durable generic GitHub publication

- [x] Add failing adapter tests in `tests/test_github_work.py` for operation-marked comment reconciliation, additive assignment, source conflict, and preserved comments.
- [x] Implement `GitHubWriter.publish_work(repo, number, report, expected_source, target_kind, target, operation_id, worker_id, before_write=None)` in `app/github_write.py`; same confirmation shape as publish_bug.
- [x] Run adapter suite, including old bug publication cases.

## Task 2 — Professional decisions and six skills

- [x] Extend result schema/parser and prompts with allowlisted `team_decision`, backward compatible old artifacts.
- [x] Update all six SKILL.md files with standing duty, evidence-based next step, colleague handoff and exception responsibilities.
- [x] Test parsing/prompt contracts and validate six skills.

## Task 3 — Team routing and handoff receipts

- [x] Add failing team E2E tests for all6, review gates, human inbox, cycles, root source/rebind and retries.
- [x] Add `team_autonomy` and `handoff_routes` project policy, generic outbox fields and receipt table.
- [x] Implement deterministic `app/teamwork.py` routing/provenance; generalize `app/autonomy.py` preparation/delivery/finalize, preserving T02 behavior.
- [x] Wire runtime, employee context and receipt endpoints. Preserve manual A1 operation and original human approval handoff.
- [x] Run the team and regression suites.

## Task 4 — Reviewable team interface and documentation

- [x] Expose policy for all6 in project form; show colleague/human receipt states, owner, next step and exceptions.
- [x] Add human inbox accept/complete actions; refresh existing UI without disrupting forms.
- [x] Update README and operational/SRS addendum with exact defaults and limits.
- [x] Run syntax/full regression, local UI review and real Codex/fake GitHub smoke; restart the background service with verified code.

## Execution

The user explicitly requested implementation. Proceed in the current workspace; do not create or commit an unrelated drive-level repository. Independent adapter, skill and UI work may be delegated under the dispatching skill, with integration and end-to-end verification by the primary implementer.
