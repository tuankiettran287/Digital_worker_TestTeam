# Kiểm chứng đội DW headless và Gmail pilot — 25/11/2026

## Phạm vi đã triển khai

Đã thêm vai trò/skill P01, hồ sơ việc gốc xuyên source version/CI attempt, trạng thái assignee/blocker, xác minh trách nhiệm và phản hồi. Service chạy nền không mở HTTP; CLI có xác thực để cấu hình, xem việc/receipt, review, retry và xác minh. Email chọn mailbox từ tài khoản người đang giữ trách nhiệm; thiếu mail/config giữ chờ. Gmail SMTP và local spool tách khỏi runtime/AI.

## Kiểm thử

- Full regression `pytest tests -q --tb=short -p no:cacheprovider` đạt **601 passed, 1 skipped, 56 subtests passed** trong334,23giây. Skip do symlink Windows; một cảnh báo Starlette/httpx hiện có.
- Sau sửa cuối để loại thông báo dữ liệu mẫu, suite mail transport/outbox/cases/headless/environment đạt **66 passed**. Bao gồm Gmail SMTP fake, TLS, MIME tiếng Việt, atomic spool, exact artifact, đúng người nhận, scope/reassignment, stale claim, restart/uncertain DATA, queue fairness, atomic config, token auth, case continuity/migration và báo cáo cùng lượt intake.
- Thứ tự đầu tiên của report từng đọc snapshot trước reconcile; test đỏ tái hiện, đã sửa để P01/M01/L01 nhận trạng thái hồ sơ mới sau intake trước khi soạn báo cáo.
- Review độc lập đã tìm và kiểm chứng các sửa cho quyền gửi, version binding, case verification atomic, source identity, atomic configuration, Windows PID identity và credential isolation. Mail/operator env bị loại khỏi Codex/Git/test subprocess; test native Python xác nhận không đọc được hai secret giả lập.
- SKILL.md P01 qua quick_validate; toàn bộ Python source được parse AST. Không phát triển UI mới.

## Smoke Codex thật, không gửi mail ra ngoài

Lệnh `python -m scripts.smoke_headless --directory ABSOLUTE_NEW_WRITABLE_DIRECTORY`. Kết quả thành công:

`C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/headless-smoke2/result.json`

P01 tự nhận duty từ service tick, dùng Codex CLI thật đọc hồ sơ và soạn báo cáo, hoàn tất bàn giao cho PM. Outbox tạo **2 file .eml**: một yêu cầu xác minh hồ sơ và một báo cáo P01 có mã/lệnh bàn giao. Poll lại không tạo file trùng. Hồ sơ gốc giữ **awaiting_verification**, không bị đóng vì đã có output/mail. `http_server_started=false`, `real_github_writes=false`, `real_email_sent=false`, email state chỉ spooled. Địa chỉ thử nghiệm chỉ nằm trong fixture smoke, không là cấu hình mặc định.

## Vận hành thực tế trên máy

Đã dừng service web cũ và chạy `start-worker.ps1` trên dữ liệu hiện có. Quan sát worker PID256 còn sống, record status running,7 employee, cổng8765 không còn listener; log stderr rỗng. Mail mode mặc định disabled.10 thông báo từ dữ liệu mẫu cũ đã bị thu hồi; không có accepted mail và không có địa chỉ Gmail/recipient thực tế được ghi cứng.

Start/stop Windows còn được kiểm tra ở data directory riêng có dấu cách, dừng graceful bằng sentinel. Forged/stale PID record bị từ chối, tiến trình không liên quan được giữ nguyên. CIM command-line branch không kiểm tra được trong sandbox bị hạn chế; nhánh kiểm tra process image/creation đã qua smoke. Bản ghi PID là chi tiết phiên chạy, có thể đổi khi restart.

## Giới hạn đã nêu rõ

- Chưa có Gmail sender/App Password/mail người nhận; chưa kiểm chứng chuyển phát Gmail live, người nhận đọc mail hay Outlook.
- Pilot chỉ outbound email; phản hồi qua GitHub hoặc CLI, chưa đọc lệnh email reply hay tham gia voice meeting.
- Case verified là human_attestation có evidence, không tự tuyên bố đã chạy CI. Một vòng mới vẫn cần cập nhật nguồn hoặc retry bước phù hợp.
- Vòng A01 tự sửa và PR review hoạt động; A01→A02→A01 sau giới hạn sửa có thể chuyển Validator. Chưa bỏ guard để tạo PR/job lặp.
- Service chưa tự khởi động cùng Windows. SMTP accepted chỉ là server nhận; uncertain không tự resend, cần admin đối soát.

Thiết kế: `docs/OPERATING-MODEL-v0.5.md`; thao tác và cấu hình: `docs/HEADLESS-OPERATIONS.md`.
