# Frontend/backend directory layout implementation plan

**Goal:** Organize product source into frontend/ and backend/ and run the existing project.

**Architecture:** Keep the current FastAPI + vanilla JavaScript application and same-origin /api and /static URLs. Move web assets into frontend/, Python app/tests/scripts/configs/dependencies into backend/. Root launchers remain shortcuts. Runtime data/, local .env, .venv, docs/ and .agents/ stay at the repository root so stored paths, identities and private files remain valid.

**Scope:** User explicitly requested this mechanical structure change and startup. No product redesign or provider changes. Preserve every existing uncommitted change.

- [x] Stop the verified UI process; record current data counts without exposing credentials.
- [x] Move source directories with checked absolute paths inside F:/Digital_worker; move the Node UI tests into frontend/tests/.
- [x] Centralize repository/backend/frontend paths; fix static serving, skill loading and default data paths. Retain backend CWD for Python subprocess imports.
- [x] Update root launchers, test discovery, dependency entrypoint and active README/CLI examples.
- [x] Run relevant regressions and browser startup/login/assets checks; independent review found no remaining issues. 689 backend +56subtests and8UI; all807 tests collect.
- [x] Start the mail-disabled demo at port8765, preserving accounts/data, and report final structure and URL.

Evidence: docs/verification/2026-11-27-frontend-backend-layout.md.
