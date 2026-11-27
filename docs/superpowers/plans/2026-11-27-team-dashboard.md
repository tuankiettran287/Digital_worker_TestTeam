# Team Dashboard Implementation Plan

> **For agentic workers:** Use executing-plans and test-driven-development for backend behavior; ui-design for rendered UI QA. Scope delegated tasks to disjoint files.

**Goal:** UI liquid glass dùng issue GitHub thật, thể hiện vòng trách nhiệm của 7 DW và thao tác người phụ trách, có sơ đồ trong README.

**Architecture:** Giữ runtime/Store/WorkCases; thêm dashboard projection và UI. Demo entry point tắt email. Audit workflow loops trước khi thay đổi để giữ same-PR, evidence và giới hạn vòng lặp.

**Tech Stack:** FastAPI, SQLite, vanilla JavaScript, CSS/SVG, pytest, Playwright.

**Spec:** docs/superpowers/specs/2026-11-27-team-dashboard-design.md

## Global Constraints

- Không tạo dữ liệu/issue/metric/CI thành công giả; nguồn GitHub thật.
- Không tự merge; giữ quyền và tính toàn vẹn source/project/PR.
- Demo không gửi mail; không đưa token vào URL, HTML hoặc log.
- UI responsive 390/1024/1440; nội dung tiếng Việt; keyboard và reduced motion.
- Sơ đồ README phản ánh code đã thực thi và giới hạn thực tế.

## Review Focus

- Project scope và trách nhiệm khi xem/xác minh hồ sơ.
- Auto refresh không xóa form đang nhập hoặc làm lẫn project.
- Lỗi mạng/empty data không biến thành số liệu/thành công giả.
- Giữ PR identity và loop budget khi A02 yêu cầu A01 sửa.
- Demo thực sự tắt mail dù môi trường có Gmail được cấu hình.

## Tasks

- [x] Baseline: inspected existing UI at 390/1024/1440; mapped current APIs and handoff restrictions.
- [x] Dashboard API + case UI mutations + deterministic mail-off demo launcher; 7 tests RED→GREEN, 25 scoped regression tests passed.
- [x] Workflow loop audit and targeted corrections; 5 loop tests RED→GREEN and 30 scoped tests passed; same-job/same-PR feedback bounded at 2 rounds.
- [x] Dashboard shell, Fluent + glass design system, operational flow, cases/actions/timeline; existing screens retained.
- [x] README demo instructions and 3 Mermaid diagrams; true repo assignment/empty state and pilot limits documented; SVG parsed/rendered.
- [x] Browser at 390/1024/1440; navigation, profile, form validation, case actions (QA-only network fixture), error/recovery and keyboard checked.
- [x] Fresh backend/frontend review; 3 frontend findings reproduced and fixed; full regression 728 passed, 1 skipped, 56 subtests passed. Evidence docs/verification/2026-11-27-team-dashboard.md; demo http://127.0.0.1:8765.

## Rulings

User chose GitHub issues from a real project over simulation. No synthetic seeded activity or auto-created demo issue is authorized. Continue UI/flow implementation while awaiting repo identifier.

User clarified repo is assigned later per project, not the system source repo. Implemented empty onboarding rather than asking again or filling fake backlog. User additionally selected Microsoft Fluent / Windows11 layout combined with liquid glass; existing CSS/JS stack retained.

Existing first-sync baseline contract retained and documented; it does not imply every historic issue is executed. No new forced batch publishing. M01/P01 involvement remains actual scheduled/assigned work rather than artificial job generation on every case transition. No deferred minors or unresolved review findings; live project verification awaits PM assignment.
