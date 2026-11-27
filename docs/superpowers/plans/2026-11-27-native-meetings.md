# Native meetings implementation plan

> **For agentic workers:** Follow test-driven-development for behavior, ui-design for rendered UI, and verification-before-completion. Preserve prior auth/multi-project/UI work.

**Goal:** Project-scoped native DW meetings with real role opinions, minutes and accountable actions.

**Architecture:** Persistent meeting service; serial existing queue/CLI turns; dedicated UI module; explicit human confirmation for decisions/actions.

**Spec:** docs/superpowers/specs/2026-11-27-native-meetings-design.md

## Constraints

- No fake demo meetings, scripted opinions, external meeting joins or GitHub/mail mutations.
- Authenticated project scope, active appointed DWs, host/owner/assigner controls.
- At most one turn/participant/round, bounded rounds/context; idempotent recovery.
- Conversation is not business approval; normal A01/test/source guards stay enforced.
- Do not inflate business cases/counters with discussion turns.

## Tasks

- [x] Meeting service/router, DB migration, runtime/role integration and filters; tests RED→GREEN.
- [x] Meeting directory/create/room/transcript/minutes/actions UI integrated with auth reset and navigation.
- [x] Resolve voice preference: user selected chat-only pilot; no voice integration.
- [x] Functional/browser/permission QA; fresh review and two actual CLI turns (A01→T01).
- [x] Full regression after backend integration, README/evidence update and final running demo.

Evidence: docs/verification/2026-11-27-native-meetings.md. Full800 passed/1skipped/56subtests; final meeting25 passed; UI8 passed;2realCodexCLI turns. No remaining review findings.
