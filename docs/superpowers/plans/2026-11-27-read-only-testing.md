# Read-only GitHub testing implementation plan

**Goal:** Read GitHub backlog/code, execute Testing work locally and export reports without GitHub write access.

**Spec:** docs/superpowers/specs/2026-11-27-read-only-testing-design.md

**Contract:** project.github_mode is read_only (default) or read_write (explicit legacy opt-in). Stored repo is canonical owner/repo. Runtime mode controls every remote mutation, including retries, not just UI toggles. Existing team/test/approval/source guards remain.

- [x] Normalize URL inputs + migrate/store project mode and update API/CLI fields. Tests RED→GREEN.
- [x] Local team handoffs and A01 local execution/evidence without remote writes. Tests use poison writers + real Git/pytest.
- [x] Durable versioned reports and scoped download APIs; frontend read-only copy and report downloads. Tests escape/isolation/idempotency.
- [x] Integrate, independently review and fix findings, run appropriate regression + real browser creation/download QA.
- [x] Restart existing demo, retain accounts/data and update README/SRS/evidence around read-only Testing.

Evidence: docs/verification/2026-11-27-read-only-testing.md. Backend regression 894 passed, 1 Windows privilege skip and 56 subtests; frontend 12 passed. Real Codex/local Git/pytest and browser report downloads passed without GitHub mutations or mail.

No test may publish to GitHub or send mail. New test fixtures exercising prior publishing must explicitly request read_write, rather than weakening the new read_only default.
