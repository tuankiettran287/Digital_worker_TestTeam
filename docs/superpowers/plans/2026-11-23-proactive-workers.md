# Proactive Digital Worker Implementation Plan

The user requires employees to discover and perform their standing duties automatically. Their concrete authorized example is DW-T02 detecting new backlog, standardizing a bug, updating GitHub and assigning a person or another DW. This supersedes the earlier A1-only limitation for these narrowly scoped Bug Writer actions. Codex still produces text in an isolated runtime. The application executes the authorized, auditable GitHub mutations.

## Deliverable

After PM binds a project repository and commissions employees, background monitoring discovers suitable work without a per-issue command or DW-specific label. Known DW labels remain supported as explicit routing. Standard issue labels/body sections provide automatic detection for the six responsibilities. Daily L01 and weekly M01 duties operate from real project backlog. A reviewed T01 draft can hand off to A01 automatically when framework context exists.

New projects default to monitoring enabled, including setup records whose repository has not yet been entered. The service waits for a valid repository and active appointments. A project can be paused by its owner. Real repository assignment remains future PM setup per the user, so live external writes cannot be exercised today. Tests use isolated fake GitHub and Codex adapters, plus the installed Codex for a local draft smoke where appropriate.

## Task 1 GitHub mutation adapter

Own app/github_write.py, app/issue_content.py, tests/test_github_write.py and targeted connector normalization changes.

issue_content.source_body(body) strips only the exact owned normalized-report block, preserving author notes. issue_content.content_fingerprint(issue) hashes normalized/redacted title, source body and sorted lower-case labels, excluding timestamps and the owned block. Existing connector normalization passes raw body through source_body before redact, and adds optional created_at/assignees metadata. Do not import connectors from issue_content to avoid cycles.

GitHubWriter.publish_bug(repo,number,report,expected_source,target_kind,target,operation_id) returns {url,body_applied,assignee,operation_id}. expected_source is a normalized issue payload containing title/body/labels. Read the current issue before writing. Fail with SourceChanged on closed issue, changed business input or PR. Merge an owned report block with current original notes intact. The block carries operation_id and can be reconciled on retry after a lost response. For target_kind github, add the configured username while preserving other assignees and verify returned assignment. For target_kind dw, include the intended DW handoff in the owned block. Local handoff is committed by the root controller after the external effect is confirmed.

Use gh api with stdin JSON (--input -), native argv, no shell interpolation. Limit body size to GitHub issue limits. No comments, labels, closing, deletion, code changes or repository creation. Only update issue body and configured human assignment. Preflight and postflight reads verify effects, response loss may be retried by checking operation marker and target. Do not promise a GitHub atomic compare-and-swap that the platform does not document. Concurrent remote edits remain checked optimistically just before mutation.

Test new bug merge preserving notes, repeated operation no duplicate write, changed/closed source refusal, lost response reconciliation, human assignment confirmation, invalid target and size limits. Run tests first and validator relevant module tests.

## Task 2 Background discovery and durable delivery

Root owns store.py/runtime.py/new autonomy.py/main.py/employees.py and its tests.

Project fields added are bug_autopublish (default true), bug_handoff_kind ('dw' default or 'github'), bug_handoff_target ('DW-L01' default), autonomy_started_at, monitor_interval_seconds (60 default). auto_sync now means standing background work enabled, default true for new projects. External publication is limited to real GitHub issue jobs that are new or changed after activation, with no missing mandatory information. Sample/manual inputs remain local. Existing backlog at binding establishes a baseline, unless explicitly routed with DW labels or changed afterward. Natural routing recognizes bug/defect, requirement/story/feature, automation failures, approved automation tasks and release planning. Every origin must have a stable business key and content fingerprint.

Store pending deliveries in SQLite. Check current project binding and policy version, employee appointment and issue source snapshot immediately before effects. Confirm external effect, then atomically create a uniquely linked follow-up job for a configured active DW or record the confirmed GitHub assignee, mark the delivery complete, and mark the Bug Writer work complete. Errors retry with bounded backoff and then notify the responsible person. Restart reconciles applying deliveries with the same operation_id. Pause or source change invalidates pending work. An operation already sent can complete its reconciliation without claiming a second mutation.

Periodic tick must be testable directly and run by the existing service without UI interaction. Notifications persist draft-ready, missing-info, exception and automatic handoff events per project. GET /api/notifications returns {items:[{id,job_id,project_id,project_name,title,message,created_at,read}],unread}; POST /api/notifications/{id}/read. Project scope applies to each recipient. Background monitoring shows heartbeat, errors and next action in project state.

Tests cover issue -> T02 -> GitHub report -> DW-L01 job without manual job creation/review, human target, polling repeats/restart, remote-response loss, changed source, disabled project/paused employee, standard issue recognition without DW labels, daily/weekly dedup and T01 -> A01 approved handoff. Existing review and project-isolation tests stay valid.

## Task 3 Management UI and operation

Own web files, README and background launch scripts. PM edits the monitoring interval and Bug Writer destination once per project. Default monitoring on for newly configured projects. Display background status/last check and persistent notification inbox. Refresh GET state every five seconds, preserving open forms. Users receive relevant updates when a draft, blocker or handoff is ready. Render all content safely.

Provide start-background.ps1 launching the existing local service hidden with logs and owned PID, and stop-background.ps1 stopping only the process recorded and verified for this app. No Windows startup registration in this change.

## Verification

Run all unit/API tests, Python compile and frontend syntax. Independently review the delivery state machine and binding guards. Test the automatic example against fake external adapters through the real periodic tick. Inspect management controls and notification rendering at desktop and mobile. Restart the local service with the completed code and leave it running in the background.

## Delivered behavior and evidence

Automatic monitoring defaults on after project setup. Standard issue metadata and contents route work to the six commissioned employees. L01 daily and M01 weekly summaries refresh when source backlog changes. Reviewed T01 work is handed to A01 using the current project binding. The Bug Writer workflow publishes only eligible new/changed GitHub input, confirms the effect and creates one DW handoff or records the confirmed GitHub account assignment. Internal notifications and five-second dashboard refresh report results and blockers.

The delivery ledger keeps remote confirmation separate from local finalization, retries each bounded phase and reuses operation identity after restart. Repository-specific successful baselines prevent a first read failure or repo rebind from publishing historical bugs. Business fingerprints suppress repeated publication after configuration changes, while A to B to A source changes select the current report correctly. Source conflicts remain held until business input changes or an operator records resolution. Current scope is rechecked before each external mutation.

Real Codex CLI processed an automatically discovered sample bug using the maintained T02 skill. A simulated GitHub publisher recorded one confirmed update and one queued L01 handoff. An HTTP integration test started the actual background loops and reached the same handoff using only project setup and read requests, with no work, sync or review commands. Tests cover both real-loop behavior and response-loss/conflict recovery. Live GitHub publication remains unverified because the user has no project repository yet.

The local service was launched independently with start-background.ps1 on 127.0.0.1:8765. The sample project's automatic setting is enabled and waits for a PM-assigned repo. Desktop 1440 and mobile 390 management and notification views rendered without horizontal overflow or JavaScript errors. The service continues after the verification browser is closed.
