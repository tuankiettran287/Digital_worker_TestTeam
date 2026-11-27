# Auth, multi-project assignment and complete UI implementation plan

> **For agentic workers:** Use test-driven-development for backend behavior, ui-design for screen implementation, and verification-before-completion. Independent file ownership below avoids conflicting edits.

**Goal:** Username/password web login, explicit multi-project appointments, and a coherent redesign of all current UI screens.

**Architecture:** Password service over current Store and sessions; batch assignment/portfolio module mounted by main; existing vanilla frontend retained and organized by screen.

**Tech Stack:** Python/FastAPI/SQLite, standard-library KDF, JavaScript/CSS/SVG, pytest, Playwright.

**Spec:** docs/superpowers/specs/2026-11-27-auth-multiproject-ui-design.md

## Constraints and interfaces

- Preserve prior uncommitted dashboard/team-loop implementation; no external GitHub/mail mutation, no seeded demo projects.
- Auth owns app/store.py, app/main.py, app/manage.py, app/passwords.py and auth tests. POST /api/login accepts username/password (legacy token integration remains compatible); POST /api/account/password accepts current_password/new_password and rotates sessions. Initial local credentials: data-dir/bootstrap-login.json, username/password fields, protected file, never printed.
- Multi-project module owns app/assignments.py and its tests. Provide register_routes(app,store,runtime,current_user) for main to call; don't edit main/store. GET /api/portfolio returns scoped project metadata + worker/job/case counts. POST /api/assignments/bulk accepts project_ids,worker_ids,appointment (five people + sla_hours); response counts and per-target results, atomic/idempotent.
- Frontend owns web/* and optional additional CSS/JS files. Coordinate schema with backend agents before wiring. All existing screens and dialogs must function.
- Root owns docs, browser QA, integration and full regression. No passwords in chat, code, CLI args, logs or API validation responses.

## Tasks

- [x] Capture current pages, confirm multi-project scheduling and screen/data contracts.
- [x] Auth migration, KDF/session/login/own-password change/bootstrap/CLI; RED→GREEN.
- [x] Atomic batch appointments + portfolio and isolation tests; RED→GREEN.
- [x] Redesign login and every existing screen/dialog; implement batch appointment UI and password change.
- [x] Integrate APIs, restart demo, browser functional/visual QA at three widths and error states.
- [x] Fresh code review, fix material findings with regressions; full test suite and docs/evidence update.

Evidence: docs/verification/2026-11-27-auth-multiproject-ui.md. 777 passed, 1 skipped, 56 subtests. Native meeting extension is tracked separately.

## Decisions

The user selected the existing Fluent + liquid glass direction, username/password login and multiple project assignments. Keep stored internal identities/CLI bearer access compatible. Initial administrator password is random and local, not shared through chat. No increase in AI concurrency is implied by multiple appointments.
