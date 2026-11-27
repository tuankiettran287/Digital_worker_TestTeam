# Kiểm chứng cấu trúc frontend/backend — 27/11/2026

## Phạm vi

Đưa giao diện vào `frontend/public`, Node test vào `frontend/tests`; API/runtime/test/script/config/dependency Python vào `backend`. Giữ thư mục dữ liệu, tài khoản, `.env`, `.venv` và skill tại gốc. Root launcher tiếp tục chạy được.

## Kết quả

- Regression sau di chuyển: **689 passed, 56 subtests passed**, 197.31 giây, exit 0. Log/JUnit: `ly27reg.log` và `ly27reg.xml` tại `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9`.
- Lượt này không chạy lại bốn tập Git lâu: `test_repository.py`, `test_automation_execution.py`, `test_pr_review_followup.py`, `test_team_loop_v06.py`; các file nghiệp vụ đó chỉ đổi vị trí. Đây không phải kết quả full suite. Toàn bộ test vẫn collect thành công: **807 test**.
- **8/8 Node UI test** đạt từ vị trí mới. Bốn module JS qua syntax check; `pip check` không có lỗi; các launcher PowerShell qua parser.
- Có 4 regression về path: data/skill độc lập cwd, data environment/override, phục vụ asset cùng origin và không lộ backend/UI tests, đường dẫn mail tương đối vẫn trỏ về dữ liệu gốc.
- Kiểm tra tập trung ban đầu: 60 backend +14 subtests; 17 headless/MCP stdio; 60 path/mail/transport. Có phần trùng với lượt689, không cộng các nhóm thành tổng.

## Runtime và trình duyệt

`start-demo.ps1` đã start/reuse thành công tại `http://127.0.0.1:8765`, backend được nạp từ thư mục mới. Health: `status=ok`, `ui_demo=true`, `mail_enabled=false`; Codex/GitHub CLI có sẵn. Chưa gán repo dự án thật.

Playwright đăng nhập bằng credential đã có trước khi di chuyển, đọc đủ 8 asset HTTP200, chuyển đủ 6 màn hình ở 1440 và390 px: không page error hoặc tràn ngang. Evidence: `layout-ui-qa.json`, `layout-ui-1440.png` cùng thư mục trên. Browser QA đã đóng; service demo vẫn chạy.

Số liệu trước/sau: `data/ui-demo` có1user,0project,0job,0meeting; `data` có1user,1project,6job. Không chuyển database, credential hoặc tạo project/issue mẫu. Không gọi GitHub hoặc gửi mail để kiểm chứng.

## Review và lỗi đã sửa

Reviewer độc lập kiểm tra import/cwd, skill hash, subprocess MCP, static boundary, data/CLI và start/stop identity; không còn finding.

- Đường dẫn mail tương đối từng bị tính từ cwd backend sau di chuyển. Đã chuẩn hóa token/ledger/spool về workspace root, bao gồm entrypoint MCP trực tiếp.
- Helper quản trị từng đổi cwd sang backend, gây lệch đường dẫn file OAuth/token. `dw.ps1` nay giữ cwd tại root, chạy module qua `backend/run.py`, không truyền thêm PYTHONPATH vào tiến trình test/automation. Đã kiểm chứng lệnh từ thư mục khác, config mẫu mới và token-file tương đối tới data cũ.
- Root launcher giữ vị trí làm việc tại gốc; tiến trình nền dùng cwd backend, foreground dùng `--app-dir backend`. Dấu nhận diện process và đường dẫn control record giữ nguyên để stop/reuse không tác động process khác.

Các file hướng dẫn lịch sử vẫn ghi đường dẫn của thời điểm kiểm chứng cũ; README, hướng dẫn headless và Gmail hiện hành đã đổi sang cấu trúc mới. Chưa commit/push trong lần sắp xếp này.
