# Lộ trình Digital Worker Testing

Cập nhật ngày 25/11/2026. Codex CLI là AI backend; PM gán repo, framework và người chịu trách nhiệm theo từng dự án. Nguồn công việc là GitHub Issues, PR review và GitHub Actions.

| Mốc | Trạng thái | Kết quả |
| --- | --- | --- |
| Hồ sơ nhân viên và skill chuyên môn của7 DW | Hoàn tất pilot | Đã thêm P01; danh tính, bổ nhiệm, nhiệm vụ, kế hoạch, đầu ra có phiên bản và lịch sử trách nhiệm |
| Tự theo dõi, xử lý và bàn giao trong team | Hoàn tất pilot | T01/L01/A01, A02/T02/L01 và M01/L01 phối hợp qua queue, receipt, quality gate và giới hạn vòng sửa |
| A01 thực hiện công việc trên repo | Hoàn tất pilot | Đọc code, sửa script, chạy test, commit/push, tạo ready/draft PR, nhận feedback nội bộ và sửa cùng PR |
| A01 theo dõi review trực tiếp từ GitHub | Hoàn tất triển khai; kiểm chứng facade | Nhận formal review tin cậy, gộp/chống trùng, sửa cùng PR, xử lý nhận xét đến trong lúc chạy và review bị rút |
| A02 tự đọc GitHub Actions run và log fail | Hoàn tất triển khai; kiểm chứng facade | Tự nhận run/attempt lỗi, đọc log có giới hạn, đối chiếu lịch sử, bàn giao A01/T02/Validator; T02 công bố issue mới có đối soát |
| Vận hành nền, hồ sơ vấn đề gốc và email | Hoàn tất pilot headless; Gmail live chờ cấu hình admin | Worker không HTTP, CLI có xác thực, Gmail adapter/outbox, P01 theo dõi cam kết; 601 test regression, 66 test tập trung, smoke Codex + .eml |
| Gmail MCP trực tiếp trong runtime | Đã tích hợp và nạp worker; OAuth/mailbox live chờ admin | 688 test đạt, 1 skipped, 56 subtest đạt; 6 smoke scenario qua MCP stdio thật, provider giả; [kiểm chứng](verification/2026-11-25-gmail-mcp.md), [cấp quyền Gmail](GMAIL-MCP.md) |
| Người nhận mail thuộc repo GitHub dự án | Đã tích hợp và nạp worker | Giữ phân công, xác minh collaborator trước gửi, chờ quyền khi chưa đủ; 716 test đạt, 1 skipped, 56 subtest đạt; [kiểm chứng](verification/2026-11-25-github-mail-recipients.md) |
| Pilot trên dự án thật | Chờ PM gán repo và framework | Xác minh quyền GitHub, commands, test data, môi trường, tốc độ, chất lượng và cách team review |
| Vận hành nhiều dự án | Sau pilot thật | Lịch làm việc/SLA, triển khai service, SSO, retention, webhook và kiểm soát chi phí/đồng thời |

Mốc đang thực hiện không bao gồm tự merge PR. Kết quả test, approval, review và merge là các sự kiện riêng, được ghi nhận theo bằng chứng. Các giới hạn xác minh hiện hành nằm trong `docs/verification`.

Mốc kế tiếp là admin cấu hình mail và pilot trên repo PM gán: xác minh Gmail thật, framework/lệnh/test data, nguồn CI, người nhận và chất lượng phối hợp. Thiết kế hiện hành tại `docs/OPERATING-MODEL-v0.5.md`, thao tác tại `docs/HEADLESS-OPERATIONS.md`. Không tự gán địa chỉ hoặc repo thay người quản lý. Outlook và email inbound triển khai sau pilot Gmail. Vòng A01→A02→A01 tự tiếp tục cùng PR sau khi hết lượt sửa cần mốc riêng, có evidence tiến triển và giới hạn; không nới guard chống vòng lặp hiện tại.
