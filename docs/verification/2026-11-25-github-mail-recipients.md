# Kiểm chứng người nhận mail theo repo GitHub — 25/11/2026

## Hành vi đã triển khai

- Áp dụng cho cả 7 DW: giữ người nhận theo phân công, yêu cầu thêm collaborator của repo dự án trước intent gửi. Không broadcast thành viên repo, không gửi quản lý ngoài repo.
- Admin liên kết user nội bộ với GitHub username duy nhất bằng `worker_cli set-github-login`; email nhập riêng qua `set-email`. Hỗ trợ managed username có `_`.
- GitHub CLI kiểm tra endpoint collaborator trên github.com, chỉ HTTP 204 mới cho phép; public visibility, local admin và lời mời chưa có hiệu lực không thay thế được kết quả này.
- Thiếu repo/username hoặc chưa xác minh được giữ `waiting_membership`, tự thử lại sau 60 giây. Không có cache quyền hoặc bypass production.
- Đối chiếu lại claim, phân công, email, username và repo sau API. Job completed vẫn giữ repo nguồn, không dùng quyền repo mới để gửi nội dung cũ.
- Callback GitHub có timeout riêng; ngân sách I/O của MCP chỉ tạm dừng trong callback, sau đó tiếp tục giới hạn việc gửi/đọc receipt. Đối soát thư cũ chỉ đọc vẫn hoạt động độc lập với membership hiện tại.

## Bằng chứng kiểm thử

Kiểm thử RED ban đầu: 23 ca thất bại do chưa có mapping, collaborator check và CLI. Sau triển khai, bộ tập trung ban đầu đạt 71 test, 14 subtest. Reviewer độc lập phát hiện ba vấn đề quan trọng (timeout, managed username, job repo cũ); từng vấn đề có kiểm thử tái hiện thất bại trước khi sửa. Bộ membership/transport sau sửa đạt 56 test, gồm cả timeout gửi vẫn bị giới hạn. Reviewer không có minor finding.

Bộ MCP stdio kiểm tra cả 7 DW trong hai tình huống: thành viên hợp lệ gửi được và người ngoài repo không tạo provider submission. GitHub/provider đều là fixture offline; không kết nối GitHub hoặc gửi Gmail thật trong kiểm thử.

Full regression cuối: **716 passed, 1 skipped, 56 subtests passed** trong 346.20 giây, exit code 0. `pip check`: không có dependency lỗi. Log và JUnit: `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/mmf.log` và `mmf.xml`. Chạy `python -m pytest tests -q --tb=short -p no:cacheprovider` với basetemp ngắn trong artifact root để tránh giới hạn đường dẫn Git trên Windows.

## Worker nền đã xác minh

Sau restart: process đang chạy, identity khớp PID record, không có HTTP listener trên 8765, stderr 0 byte. Database đã có cột `github_login` và unique index không phân biệt hoa thường. Mail mode `gmail_mcp`, đang chờ cấu hình Gmail; outbox gồm 10 mẫu cũ cancelled, không có thư được gửi trong nhiệm vụ này.

Chưa có repo dự án/mailbox OAuth/email người nhận thật nên chưa xác minh collaborator hoặc Gmail trên tài khoản thật. Admin khai báo khi có phân công; không hardcode tài khoản. Việc thu hồi quyền GitHub sau kết quả API và trước Gmail nhận vẫn có khoảng đua giữa hai dịch vụ; thư đã được Gmail nhận không thể thu hồi bằng gate này.
