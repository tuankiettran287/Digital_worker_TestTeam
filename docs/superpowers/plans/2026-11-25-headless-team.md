# Headless DW Team Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans; isolated mail transport, email outbox and headless CLI use superpowers:dispatching-parallel-agents. Verify task-by-task.

**Goal:** Service tự vận hành 7 vai trò, giữ vấn đề gốc và gửi email cho đúng người khi cần xử lý, không phụ thuộc UI.

**Architecture:** Giữ runtime/queue, thêm case tracking và email delivery tách transport; một daemon không HTTP. CLI vận hành bằng quyền tài khoản.

**Tech Stack:** Python stdlib SMTP/email, SQLite, Codex CLI, gh.

**Spec:** `docs/superpowers/specs/2026-11-25-headless-team-design.md`

## Global Constraints
- Không hardcode địa chỉ mail; admin cấu hình sau. Gmail pilot, Outlook adapter sau.
- Không đổi job.completed thành xác nhận vấn đề đã giải quyết.
- Chưa có cấu hình/recipient không được ghi sent; ambiguous SMTP không tự gửi lại.
- Không UI mới, không commit drive-level repo F:/.

## Review Focus
- Gửi sai người sau đổi bổ nhiệm/phạm vi/mail.
- Mất mail do audit cursor tiến trước outbox hoặc mặc định bỏ lịch sử.
- Gửi trùng sau crash/lost DATA response.
- Hồ sơ đóng dù chỉ tạo issue/PR hoặc hết job trong queue.
- Service email hoặc report lỗi làm dừng theo dõi công việc.

### Task 1: Gmail transport
- [x] Test đỏ TLS/config/MIME/pre-DATA/uncertain.
- [x] Implement `app/mail_transport.py`, targeted test xanh.

### Task 2: Email outbox
- [x] Test đỏ chọn người/sự kiện, dedup, thiếu email/config, crash/retry.
- [x] Implement `app/email_notifications.py`; root nối runtime.

### Task 3: Hồ sơ việc gốc và P01
- [x] Test đỏ trạng thái hồ sơ, authorization, xác nhận bằng evidence.
- [x] Implement `app/work_cases.py`, P01 role/skill/report; bổ sung ngữ cảnh M01/L01.

### Task 4: Vận hành headless
- [x] Implement daemon, CLI config/status/set-email/retry/receipt/case verification.
- [x] Scripts nền có identity-checked stop; test smoke không HTTP.

### Task 5: Review và bàn giao
- [x] Integration mail/spool, full regression, review độc lập.
- [x] Cập nhật thiết kế/SRS/README/config mẫu; ghi rõ giới hạn chưa có mail live.

## Ledger
- Người dùng đã chốt Gmail pilot, email do admin nhập sau; không yêu cầu lại địa chỉ.
- Chọn SMTP adapter cho pilot, provider boundary cho Outlook. Không gửi live khi chưa có cấu hình.
- Thiết kế trạng thái hồ sơ riêng trước; automatic A01↔A02 repair resumption cùng PR là vòng cần triển khai riêng khi đủ acceptance, không nới loop guard tạo PR mới vô hạn.
- Các phụ tác bị gián đoạn quota trước khi ghi code; root triển khai inline và sau đó dùng reviewer/implementer theo phạm vi riêng khi công cụ hoạt động lại.
- Review tìm các lỗi quyền recipient, stale artifact, claim lease, starvation, SMTP ambiguity, case continuity, CLI auth/atomic config và env credential inheritance; đã có regression đỏ→xanh.
- Kết quả: full601 passed/1skip/56subtests; targeted66 passed sau sửa cuối; smoke headless2 Codex thật/P01 +2 MIME files, không GitHub/mail live. Case vẫn chờ xác minh.
- Đã chuyển service chính sang headless, không listener8765. Email disabled, admin sẽ nhập tài khoản/người nhận sau. Hồ sơ kiểm chứng: `docs/verification/2026-11-25-headless-team.md`.
