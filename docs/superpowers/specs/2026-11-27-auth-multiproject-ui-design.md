# Username/password, multi-project assignments and complete UI

User request: one DW may work on multiple assigned projects; sign in with username/password; redesign all screens in the established Microsoft Fluent + liquid glass style. Preserve the existing dashboard/team-loop work on this branch.

## Scope and behavior

- Existing composite project/worker appointments already support multiple projects. Add an explicit batch appointment UI with project/worker selection, accountable people and SLA; atomic API validates every scope/person before any commit. Idempotent repeat must not supersede active jobs. No repo/framework is copied between projects. AI execution remains sequential across the durable queue.
- Login form uses username and password only, with a working password visibility control, error/loading states and browser autocomplete. Bearer tokens and legacy token login API remain for existing CLI/integration compatibility, not as the web login flow.
- Store password hashes with unique random salt and an adaptive password KDF. No password in argv/logs/API output. Bootstrap administrator credentials generated once, stored in a protected ignored file under the selected data directory. Never hardcode a demo password or replace an existing configured password. CLI can interactively set/reset account credentials; authenticated users can change their own password, invalidating prior sessions.
- Limit failed password attempts and use generic login failures. Preserve password whitespace. Authentication request validation must not echo credential inputs. Username uniqueness is case-insensitive, independent of stable internal user IDs. Password login/session issuance and password reset/session invalidation must be consistent under concurrent requests.
- Keep the mail-disabled UI demo profile. No synthetic project/issue is created for demonstration. PM assigns real GitHub repos per project.

## Screen design

1. Sign in: two-column welcome/workspace composition on desktop, single-column mobile, credentials form, no token field or hidden login bypass.
2. Dashboard: retain existing real counters and lifecycle flow, improve project context and links into assignments/work.
3. Team: compact searchable directory with workload/state, visible project memberships and batch appointment entry; profiles keep skills/plans/history.
4. Projects: portfolio overview for all authorized projects, followed by selected-project views for overview, appointments and jobs. Clear switching and current repo; no giant scroll of unrelated settings.
5. Collaboration: actionable receipts with sender→recipient, source/context/state and clear accept/complete/revise controls; filtering/search and true empty states.
6. Notifications: readable event hierarchy, unread/read state, project context and working actions/filtering.
7. Dialogs: consistent Fluent spacing, headers, scroll areas and actions; project configuration groups basic/advanced settings; worker/review/job/case/profile/password dialogs share the system.

Reuse FastAPI + SQLite + vanilla JS/CSS. Preserve existing IDs, handlers, APIs, project permissions and workflow safeguards. Desktop 1440, laptop1024, mobile390; no horizontal overflow; semantic controls, labels/focus and reduced motion.

## Approach

Extend existing Store/authentication rather than adding an external identity service or fixed demo account. Extend appointment transactions instead of performing unrelated per-project requests with silent partial success. Redesign each screen's information hierarchy instead of changing only the global colors.

## Verification

Tests for hashing/migration/bootstrap, password whitespace, session reset/concurrency, lockout and secret-redacted errors; batch scope, rollback, duplicate/idempotent inputs and true multi-project isolation. Browser checks all screens, forms, password flow and multi-project selections, error/empty/populated QA-only fixtures, 390/1024/1440. Full regression and fresh independent review before reporting completion.
