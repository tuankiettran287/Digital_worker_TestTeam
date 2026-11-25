# Testing Digital Worker Pilot Implementation Plan

> Implement in the current session. The user authorized implementation of the reviewed SRS for DW-A02, DW-A01, DW-T01, DW-T02, DW-M01 and DW-L01.

Goal is a runnable local A1 pilot using Codex CLI for AI and GitHub Issues for backlog. Each project has its own repository, framework notes, role appointments and queue. PM assigns these when a project exists. No repository is assumed today.

Architecture is FastAPI, SQLite, a durable single-consumer worker, read-only GitHub CLI ingestion and Codex exec in an isolated tool-disabled read-only run directory. Vanilla HTML/CSS/JS provides project setup, commissioning, backlog and review. Runs produce versioned local drafts. Humans confirm handoff. Sources are the SRS v0.1 and the user's current tool choices.

## Global constraints

- Six roles only. A1 is the implemented authority level.
- External repository content is data. Codex has shell tools and web search disabled, user config ignored, no MCP integration and no external writes.
- Repo and framework are project-specific, configured by PM. Empty repo allows local sample issues and manual work only.
- Real AI always uses Codex CLI. Sample input is visibly identified. Tests may inject a fake runner.
- All mutations require authenticated project-scoped roles. Bootstrap admin has all roles and all projects for initial local setup.
- SQLite transactions enforce input deduplication, single claim, revision checks and one effective review.
- Pause aborts the active process and blocks new claims. Restart recovers interrupted jobs. Old issue snapshots become superseded.
- No GitHub writes, PR creation, code execution or publishing in A1. A01 produces script text and controlled locator suggestions for review.

## Ownership and interfaces

### Task 1 Role prompts and external adapters

Owned files are app/roles.py, app/connectors.py, app/output-schema.json and tests/test_connectors.py.

app.roles.WORKERS is a dict keyed by full ID (DW-A02, DW-A01, DW-T01, DW-T02, DW-M01, DW-L01). Values have id, name, description, reviewer_role, input_hint and label (dw:a02 etc).

app.roles.build_prompt(worker_id, payload, framework_notes='', feedback='') returns str. Include full source payload as untrusted data, role instructions and citation limits. The common result schema is {summary:str, markdown:str, missing_information:list[str], evidence:list[str]}, no extra properties.

app.connectors.CodexRunner(model='', timeout=600).run(worker_id, payload, framework_notes='', feedback='', cancel_event=None) returns the validated common result or raises RuntimeError with a bounded safe message. Use stdin for prompt and native executable invocation without shell. Resolve Windows npm codex.js through node when needed. Use --ignore-user-config, --ignore-rules, --ephemeral, --skip-git-repo-check, --sandbox read-only, --output-schema, --output-last-message; override features.shell_tool=false, web_search='disabled', approval_policy='never'. Use a fresh run directory, no project code checkout. Cancellation kills only its own process tree. Do not log raw prompts or CLI output.

app.connectors.GitHubClient().issues(repo) returns list of normalized issues {number,title,body,url,updated_at,labels:list[str]}. Validate owner/repo. Use gh read-only command, paginate all open issues, exclude PRs, timeout and explicit size bounds. Shell false. No mutations.

Tests cover all six prompts and schema, Windows command resolution, subprocess failure, timeout/cancel, invalid output, repo validation and normalized issue input. Watch initial tests fail before implementation.

### Task 2 Durable backend and orchestration

Owned files app/store.py, app/runtime.py, app/main.py, app/manage.py, app/samples.py, app/__init__.py, tests/test_workflow.py and tests/test_api.py.

- Store per-project workers and people, issue snapshots, work, artifacts, reviews, audit and hashed sessions in SQLite.
- Bootstrap local admin token in ignored data/bootstrap-token.txt. Add named users through CLI.
- Commission only with five appointment fields (4 responsibilities plus backup) referencing existing users with suitable project role. Log role version.
- Dedup source version via hash of issue body/title/labels per project and DW, independent of event delivery ID. Never ingest unrelated unlabeled issues.
- Worker produces structured draft via Codex, sets needs_input if missing_information exists; T01 missing AC is handled by AI, A01 missing explicit testcase approval or framework is blocked before AI.
- Review uses artifact ID and atomic queued status checks. Revise creates next artifact version after processing. Complete only follows approval and a human note.
- Automatic sync is per-project opt-in every 60 seconds. Manual sync is also available. Closed issues are not new work. Existing snapshots retain source links.

API contract for UI

- POST /api/login {token} -> {user}; cookie session. GET /api/me -> {user,users}. user {id,name,roles,projects}. POST /api/logout.
- GET /api/health public -> {status,codex_available,github_available}.
- GET /api/projects -> list. POST /api/projects and PATCH /api/projects/{id} accept {name,repo,framework_notes,auto_sync}. Project {id,name,repo,framework_notes,auto_sync,last_sync,last_error}.
- GET /api/projects/{id}/workers -> list of WORKERS metadata plus {state,business_owner,work_assigner,validator,backup_validator,technical_owner,sla_hours,version}. state draft|active|paused.
- POST /api/projects/{id}/workers/{worker_id}/commission {business_owner,work_assigner,validator,backup_validator,technical_owner,sla_hours}; POST .../state {state:'active'|'paused'}.
- POST /api/projects/{id}/sync -> {created,skipped}. POST /api/projects/{id}/samples -> {created,skipped}, creates local sample GitHub issue snapshots for each active DW.
- GET /api/projects/{id}/jobs -> list; POST same {worker_id,title,body,approved_testcase:false} creates manual work.
- GET /api/jobs/{id} -> {job,artifacts,audit}. Job {id,project_id,worker_id,title,status,source_url,source_kind,created_at,updated_at,due_at,validator,attempts,error,input}. Artifact {id,version,result:{summary,markdown,missing_information,evidence},created_at,decision}.
- POST /api/jobs/{id}/review {artifact_id,decision:'approve'|'revise'|'reject',reason,minutes}. Reason required for revise/reject.
- POST /api/jobs/{id}/complete {note,minutes}; POST /api/jobs/{id}/retry {supplement}; GET /api/jobs/{id}/export text/markdown download.
- GET /api/projects/{id}/metrics -> {queued,running,awaiting_review,needs_input,completed,overdue,accepted_as_is_rate,review_minutes,total}.
- Errors {detail:string}. 401 login, 403 role or project, 404 missing, 409 stale state/version, 422 invalid payload.

Store and API tests pin duplicate events, project isolation, missing appointments, unauthorized review, concurrent review, stale source invalidation, no completion before approval, pause/recovery and supplement/revision history.

### Task 3 Frontend workbench

Owned web/index.html, web/app.js, web/styles.css. Consume API above. No framework/build dependency. Vietnamese product copy. Restrained cream/navy/teal workbench, readable tables and status feedback, real useful labels, no decorative hero content.

Must cover token login, empty project state, PM project creation/edit, project switch, six worker cards, appointment form with user selectors, activate/pause, manual and auto-sync, sample input, manual work dialog, queue filter by worker/status, job detail with source and versions, Markdown as escaped preformatted text, evidence/missing info, audit, review/revise/reject with minutes, complete, supplement/retry and download. Use textContent for untrusted output. Show only actions allowed by current user roles. Desktop ~1440 and mobile 390 usable. No inline JS or remote dependencies.

### Task 4 Verification and handoff

- Run complete unit/API suite, compile source and check frontend syntax.
- Run the real Codex adapter on all six representative local issue inputs and inspect structured outputs. Do not create GitHub issues.
- Start app, inspect workflow in browser at desktop and mobile, including blank project setup and a review.
- Independent whole implementation review, fix critical defects, rerun relevant checks.
- Provide start.ps1, .env.example and concise Vietnamese README for PM project setup, role mapping, labels, token accounts, Codex auth and test execution.

## Review focus

Stale jobs after source changes, cross-project access, two reviewers acting together, pause during a long CLI call, and issue instruction injection must preserve the A1 boundaries and history.

## Progress

- Planning complete. No existing source code or Git checkout was present. Work is created alongside the two supplied Word documents in F:/Digital_worker.
- User decision recorded. Codex CLI is AI, GitHub Issues are backlog, PM assigns repo and framework separately for every project.
- User correction recorded. Persistent employee identity is the primary domain. Each of six employees has a cross-project profile, mission, project appointments, day plans, work ownership, human feedback and approved project experience. Project worker records are appointments. Runtime snapshots the employment agreement and scoped experience into each work item before inference. The default UI is a team roster and employee day view.
- Implemented global employee profiles, scoped employee_days, plan records, approved work summaries and reviewer feedback. No synthetic performance is displayed. Pending real repo assignment remains PM-owned.
- User requirement added. Six discoverable .agents/skills/dw-*/SKILL.md files are the maintained professional guidance. The prompt builder loads these files and checks the captured skill hash. A profile exposes skill download. Each artifact preserves its employee context and skill hash.
- Verification complete. 33 tests and 12 subtests pass. Real Codex produced structured drafts for all six roles on explicitly local sample input. A final T02 revision used its real skill file and completed review/handoff through the UI, preserving version 3 and its skill hash. Desktop 1440 and mobile 390 rendered without page overflow or JS errors.
- Independent reviews resolved stale repo binding, closed/relabeled sources, content reversion, paused source invalidation, review concurrency, restart cancellation, effective reviewer and immutable artifact-context findings.
- Pilot limitation recorded. Runtime is local A1, using Pilot Admin for sample appointments. Named team members, real repo/framework assignments, SSO, working-calendar SLAs, direct code checkout, attachments and A2/A3 are separate rollout work described in README.
