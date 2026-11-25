# A01 Repository Execution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans, with independent adapter work delegated under dispatching-parallel-agents. Steps use checkbox syntax.

**Goal:** A01 autonomously reads the assigned repository, implements/repairs scripts, executes checks and opens a reviewable PR.

**Architecture:** Keep the current employee/team runtime. A durable A01 run ledger coordinates an isolated Git checkout, file-reading Codex loop, bounded test/repair loop and reconciled GitHub publication. Test and PR facts come from deterministic adapters.

**Tech Stack:** Python, SQLite, native Git/gh, Codex CLI, FastAPI, existing JS workbench.

**Spec:** `docs/superpowers/specs/2026-11-23-a01-repository-execution-design.md`

## Global Constraints

- Repo/framework and commands belong to the project; no real repo has been assigned yet.
- Keep sample jobs local; actual code execution must use isolated per-job checkouts.
- Never merge or force push; distinguish passed/failed/blocked and ready/draft PR.
- Validate live source and current grant before external writes and completion.
- Do not create a worktree of the unrelated drive-level host repository.

## Review Focus

- File traversal, symlinks, secrets, stale hashes and unrelated changes cannot enter a commit.
- Project rebind/pause/cancel during processes or network effects preserves evidence without continuing stale work.
- Restart/lost push or PR response uses the same branch/operation and never duplicates publication.
- Test exit codes/logs override AI claims, and bounded repair does not skip tests to obtain green.
- Human/peer approval, maintenance and sample behavior preserve existing team semantics.

## Task 1 — Repository and PR adapter

- [x] Write failing tests for isolated checkout, remote binding, exact staging, commit/push verification and idempotent PR publication.
- [x] Implement `app/repository.py` / `GitRepository` with prepare/status/diff/commit/push/publish_pr interfaces agreed in scoped implementation task.
- [x] Run focused offline adapter tests including real local Git fixture.

## Task 2 — Code-aware Codex worker and patch boundary

- [x] Write failing tests for tracked-file index/read requests, bounded content, allowed paths/hash checks and strict code result.
- [x] Implement `app/a01_codegen.py`, `app/a01-output-schema.json`, and update only A01 skill + role description.
- [x] Validate the skill and focused tests; keep other role JSON contract intact.

## Task 3 — Durable execution and team integration

- [x] Write failing integration tests for actual file change → checks → PR, test repair, draft on fail, timeout/cancel, restart and current source checks.
- [x] Add `app/automation.py`, `app/test_execution.py` and project `automation` policy; persist phases/evidence and bound repair/publication attempts.
- [x] Wire Runtime and scoped detail/log APIs; A01 publishes execution evidence and failure handoff to A02 without rerunning implemented scripts as a new work loop.
- [x] Preserve sample/draft mode and teach handoff renewal to hold attempted PR effects for reconciliation.

## Task 4 — Review and verify

- [x] Expose configuration, execution phase/check evidence and PR link in existing UI. Update README and SRS addendum.
- [x] Review adapters/integration independently, fix findings and run full regression.
- [x] Run real Codex + real local tests + fake GitHub smoke and desktop/mobile checks.
- [x] Restart main service and record exact verification limits.

## Execution context

User explicitly authorized this extension. Work in the existing project directory. It is untracked under an unrelated drive-level repository, so no host worktree/commit is created. Git fixture repos and future A01 checkouts are isolated under their own task directories.
