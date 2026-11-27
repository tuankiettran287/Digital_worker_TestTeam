# Lộ trình Digital Worker Testing

Cập nhật ngày 27/11/2026. Codex CLI là AI backend; PM gán repo, framework và người chịu trách nhiệm theo từng dự án. Luồng mặc định hiện hành là **GitHub chỉ đọc → phối hợp Testing local → xuất MD/HTML/ZIP**. PR/review và ghi issue bên dưới là các mốc adapter cũ, chỉ dùng khi cấu hình rõ read_write.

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
| Demo UI Fluent + liquid glass và vòng trách nhiệm | Hoàn tất triển khai; chờ PM gán repo thật | Dashboard/case actions, mail-off profile, A01→A02→cùng A01 job/PR có 2 vòng feedback; 728 test đạt, 1 skipped, 56 subtest; [kiểm chứng](verification/2026-11-27-team-dashboard.md) |
| Đăng nhập mật khẩu, phân công nhiều dự án và toàn bộ UI | Hoàn tất triển khai và kiểm chứng local | Username/password, đổi mật khẩu, atomic batch appointments và UI Fluent cho màn hình/dialog; 777 test đạt, 1 skipped, 56 subtest; [kiểm chứng](verification/2026-11-27-auth-multiproject-ui.md) |
| Phòng họp tích hợp trong workspace | Hoàn tất pilot bằng chat; kiểm chứng Codex CLI thật | Agenda, DW phản hồi nối tiếp theo vai trò, biên bản nháp/chốt và action; full800 test đạt, final25 meeting +8 UI đạt; [kiểm chứng](verification/2026-11-27-native-meetings.md) |
| Tách mã nguồn frontend/backend | Hoàn tất và đang chạy local | Frontend public/test riêng; backend app/test/script/config riêng; giữ dữ liệu và root launcher; 689 regression +56subtest +8UI đạt; [kiểm chứng](verification/2026-11-27-frontend-backend-layout.md) |
| Testing với GitHub chỉ đọc và file báo cáo | Hoàn tất triển khai và kiểm chứng local | Nhận full URL, intake/bàn giao nội bộ, A01 local, vòng A02 và report MD/HTML/ZIP; [SRS v0.7](SRS-READ-ONLY-TESTING-v0.7.md), [kiểm chứng](verification/2026-11-27-read-only-testing.md) |
| Tự nhận diện framework từ repo | Đã triển khai và kiểm chứng Codex CLI thật | Bỏ ô ghi chú, khảo sát nền có evidence/cache, chia sẻ bối cảnh cho DW và meeting, A01 tự chọn plan từ metadata; [kiểm chứng](verification/2026-11-27-auto-framework.md) |
| Pilot trên dự án thật | Chờ PM gán repo và framework | Xác minh quyền đọc GitHub, commands, test data, môi trường, chất lượng và cách team review báo cáo |
| Mở rộng vận hành nhiều dự án | Sau pilot thật | Phân công và cô lập dữ liệu đã có; tiếp tục lịch làm việc/SLA, triển khai service, SSO, retention, webhook và kiểm soát chi phí/đồng thời |

Mốc đang thực hiện không bao gồm tự merge PR. Kết quả test, approval, review và merge là các sự kiện riêng, được ghi nhận theo bằng chứng. Các giới hạn xác minh hiện hành nằm trong `docs/verification`.

Mốc kế tiếp là demo qua UI trên repo PM gán: xác minh quyền đọc, framework/lệnh/test data, nguồn CI, người xử lý và chất lượng phối hợp. Thiết kế hiện hành tại [SRS v0.7](SRS-READ-ONLY-TESTING-v0.7.md), khởi động qua `start-demo.ps1`. Vòng A01→A02→A01 giữ cùng checkpoint local và không ghi GitHub; guard nguồn/quyền và ngân sách vòng lặp vẫn có hiệu lực. Cấu hình Gmail thật, Outlook và email inbound để sau demo UI; tài liệu headless/Gmail vẫn được giữ riêng.
