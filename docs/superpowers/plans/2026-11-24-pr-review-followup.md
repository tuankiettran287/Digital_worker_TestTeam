# GitHub PR Review Followup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans with independent adapter/UI work under dispatching-parallel-agents. Steps use checkbox syntax.

**Goal:** A01 autonomously receives trusted GitHub change requests and updates its existing PR with actual test evidence.

**Architecture:** A read-only GitHub review snapshot adapter feeds a durable event/batch ledger. Runtime queues the same A01 job, reuses existing execution checkpoints and same-PR revision publication, and validates active review grants before external effects.

**Tech Stack:** Python, SQLite, gh REST, existing Codex/Git/test pipeline, FastAPI and vanilla JS.

**Spec:** `docs/superpowers/specs/2026-11-24-pr-review-followup-design.md`

## Global Constraints

- Only PRs already bound to an A01 run are monitored.
- Only project collaborators or PM-configured reviewers can trigger automatic code changes.
- Repo, framework, commands and allowed paths stay controlled by project policy.
- Never merge, force push, close issues, or trigger work from arbitrary comment instructions.
- No real project repo has been assigned; no live GitHub mutations during verification.

## Review Focus

- Restart/repeated snapshots and multiple reviewers do not duplicate or drop feedback.
- Dismissed/updated review before effects invalidates the old authorization.
- Review arriving during execution remains queued without invalidating the active claim or being lost.
- A changed PR head/base/repo, paused appointment, rebind or closed PR blocks stale writes.
- Native API pagination, bot/outsider comments and raw source content cannot broaden authority.

## Task 1 — Snapshot adapter

- [x] Add failing tests for PR/review/comment normalization, all pages, source binding, invalid metadata and timeouts.
- [x] Implement `app/github_reviews.py` with `GitHubReviews.snapshot(repo,number)` returning the agreed bounded contract; no writes.
- [x] Run focused adapter tests with fake native transport.

## Task 2 — Durable followup and execution guards

- [x] Add failing integration tests for automatic same-job revision, multiple reviewer batches, dedup, pause/rebind, withdrawal and in-flight feedback.
- [x] Implement `app/pr_reviews.py`, persisted review events/batches/watch state and policy fields.
- [x] Wire Runtime polling, execution feedback filtering/revalidation and project-scoped review details.
- [x] Update A01 skill for controller-originated external review evidence while preserving code scope.

## Task 3 — Reviewable UI and delivery

- [x] Show review policy/watch state and actual review links; preserve existing manual feedback and PR evidence.
- [x] Review integration independently and fix concrete defects.
- [x] Run full regression, native Git/test + fake GitHub workflow, browser checks and syntax checks.
- [x] Update roadmap/verification notes and restart main service.

## Next milestone

After this verified milestone, connect A02 to GitHub Actions run/failed-job logs and coordinate diagnosis with the existing A01 PR. Live project validation begins once PM binds a real repo and framework.
