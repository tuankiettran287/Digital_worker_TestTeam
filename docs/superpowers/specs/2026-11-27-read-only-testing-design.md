# Testing workspace với GitHub chỉ đọc

Người dùng làm rõ: không cần quyền ghi GitHub; DW chỉ thực hiện công việc Testing, kết quả xong xuất file báo cáo. Điều này thay thế mặc định công bố comment/issue/PR trước đó.

## Hành vi

- Nhận owner/repo, HTTPS repository URL và GitHub SSH clone URL rồi lưu duy nhất owner/repo. Không dùng URL người dùng làm endpoint tùy ý.
- Dự án mới và dự án hiện có mặc định `github_mode=read_only`; chỉ cấu hình legacy tường minh `read_write` mới giữ hành vi cũ. UI phục vụ luồng chỉ đọc theo yêu cầu hiện tại.
- GitHub chỉ là nguồn issue, code, CI/review/evidence được cấp quyền đọc. Repo riêng tư vẫn cần quyền đọc; không yêu cầu push để tạo dự án. Không tự fork, cấp quyền hoặc suy ra quyền ghi từ việc repo public.
- Team vẫn tự nhận việc, review, bàn giao và theo dõi trong workspace. Không biến read_only thành tắt phối hợp. Tuyến GitHub không ghi assignee/comment mà chuyển tới người phụ trách nội bộ với lý do rõ ràng.
- A01 đọc checkout repo, sửa automation local, chạy test và lưu evidence/patch/report; không push hay tạo/cập nhật PR trong read_only. Phạm vi file, nguồn/role/framework/testcase approval và ngân sách sửa vẫn giữ. Fail/blocked là kết quả riêng, không giả test pass.
- T02 tạo bug report local. A02 phân tích evidence; M01/L01/T01/P01 vẫn làm nhiệm vụ và bàn giao local theo luật hiện có. Không yêu cầu quyền ghi GitHub để khép phần việc local.
- Mọi đường ghi GitHub có guard current project mode, kể cả resume/retry/review/CI. Intent từ thao tác cũ đã thử ghi phải giữ đối soát, không được đổi thành bàn giao local rồi khẳng định remote thành công.
- Kết quả có file `.md`, `.html` và ZIP để tải; tự lưu trong data/reports theo project/job/version. Phân biệt bản nháp, kết quả bàn giao, test pass/fail, chờ review và hồ sơ đã verified. Không đánh đồng xuất báo cáo với nghiệm thu.
- HTML escape nội dung; file paths từ ID DB và kiểm tra containment, không export secret/cả checkout. Mỗi API tải kiểm tra scope như job hiện có; file report không nằm trong static public.

## Phân chia

Root: schema/policy project, normalize input, API/CLI contract, docs, tích hợp và QA.

Backend workflow: autonomy/teamwork/A01/review/CI write guards và regression.

Reports/UI: service export durable + runtime projection hooks, scoped routes, UI wording/report download và tests.

## Kiểm chứng

URL accepted/rejected, API/CLI canonical storage và idempotent update. Luồng thật T01→L01→A01 local cùng mock writers fail nếu bị gọi; local Git/pytest thật, no push/PR. T02/CI local reports, stale modes/old intents, permission/isolation. Report paths/HTML/download auth/idempotency. Browser tạo dự án bằng full URL, trạng thái GitHub chỉ đọc, xuất/tải report, mail-off. Không tạo issue/comment/PR/fork hoặc ghi repo GitHub thật trong kiểm chứng.
