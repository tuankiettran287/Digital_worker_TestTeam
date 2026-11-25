# GitHub Mail Recipients Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chỉ gửi thông báo DW cho người được phân công có quyền collaborator trên repo dự án.

**Architecture:** Thêm mapping GitHub username do admin quản lý. Outbox gọi endpoint kiểm tra collaborator trước intent, sau đó so lại cấu hình trong transaction; thất bại giữ waiting_membership và tự thử lại.

**Tech Stack:** Python, SQLite, GitHub CLI, pytest; Gmail MCP hiện hữu.

**Spec:** docs/superpowers/specs/2026-11-25-github-mail-recipients-design.md

## Global Constraints

- Cả 7 DW; không UI, không hardcode email, không broadcast.
- Không có bằng chứng collaborator thì không gửi; không có bypass cấu hình production.
- Không gọi mạng trong SQLite transaction; giữ claim và kiểm tra phân công sát intent.
- Chỉ admin toàn hệ thống được sửa mapping; username duy nhất không phân biệt hoa thường.
- Project chưa là Git repository độc lập (Git root là F:/); sửa tại workspace đã chỉ định, không commit/worktree trên Git root không liên quan.

## Review Focus

- Public repo không đồng nghĩa mọi GitHub user là thành viên.
- Repo, email, username hoặc claim thay đổi khi đang kiểm tra phải chặn gửi cũ.
- Lỗi mạng, 401/403/429 và phản hồi lạ không được bỏ qua gate.
- Quyền được bổ sung sau đó phải tự giải phóng thông báo còn hiệu lực, không nhân bản.
- Kiểm tra quyền không làm hỏng đối soát chỉ đọc hoặc chống trùng của Gmail MCP.

### Task 1: Identity, collaborator check and outbox gate

**Files:** app/store.py, app/connectors.py, app/worker_cli.py, app/email_notifications.py; tests/test_github_mail_membership.py, existing mail fixtures.

**Interfaces:** Store.set_github_login(actor,user_id,login); GitHubClient.is_collaborator(repo,login)->bool; EmailNotifications accepts optional github adapter.

- [x] Write tests for member/nonmember/recovery, race changes, unknown results, mapping authorization/uniqueness and CLI.
- [x] Run new tests and observe missing behavior (23 failures for missing mapping/check/CLI).
- [x] Implement mapping, exact GET collaborator check and waiting_membership preflight with 60 second retry.
- [x] Update offline fixtures to explicitly model valid membership; initial focused suite: 71 passed, 14 subtests.

### Task 2: Verify and activate

- [x] Document mapping command, API permissions and waiting behavior in Gmail/headless docs.
- [x] Run full tests with short basetemp under allowed artifact root; fresh review and fix material findings. Final: 716 passed, 1 skipped, 56 subtests passed in 346.20 seconds.
- [x] Restart existing headless service; verify process alive, no HTTP UI and migrated schema without printing credentials. Identity matches, 0 HTTP listeners, stderr 0 bytes.
- [x] Record evidence and pending live checks. No real email/provider call without mailbox and assigned repo. See docs/verification/2026-11-25-github-mail-recipients.md.

## Progress

Ruling: User request is a concrete tightening of recipients in the existing authorized email workflow; implement directly with explicit interpretation in commentary. Retain per-assignee notification selection rather than mass-mailing members.

Fresh reviewer found three Important issues, each reproduced before fixing: GitHub callback consuming MCP deadline (MailUncertain with no submission); managed username rejected; completed old job allowed by replacement repo. Fixed by pausing only the MCP I/O deadline around bounded host preflight, accepting underscore in validated usernames, and matching job project_repo to current repo. Regression tests RED→GREEN; 56 membership/transport tests passed after fixes. Submission timeout remains bounded; no new reviewer pass required. No minor findings.

Final verification: full suite 716 passed, 1 skipped, 56 subtests passed; pip check clean. Worker remains running, stderr 0 bytes. Ruling above is the only behavior interpretation; no deferred minors, no Git operations against the unrelated drive-root repository.
