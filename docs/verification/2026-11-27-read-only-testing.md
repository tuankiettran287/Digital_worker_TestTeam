# Kiểm chứng Testing với GitHub chỉ đọc — 27/11/2026

## Kết quả

Mặc định dự án mới và dự án chuyển từ schema cũ là `github_mode=read_only`. UI/API/CLI nhận URL GitHub đầy đủ, lưu `owner/repo`. DW tiếp tục phối hợp nội bộ; A01 sửa/chạy automation local, T02 tạo bug report local. Kết quả có MD/HTML/ZIP, tải theo job/version hoặc ZIP tổng hợp dự án. Không thực hiện GitHub mutation hay gửi mail trong các lượt kiểm chứng này.

## Regression

Chia bộ backend thành ba nhóm không trùng để tránh chạy lặp các ca Git nặng:

| Nhóm | Kết quả |
| --- | --- |
| Backend còn lại, bao gồm API/runtime/source URL/report/auth/meeting/mail adapters | 679 passed, 56 subtests passed, 120.20 giây |
| Sáu file autonomy/teamwork/automation execution/PR review/CI monitor/repository | 190 passed, 1 skipped, 608.67 giây |
| Read-only workflow và team loop v0.6 | 25 passed, 125.72 giây |
| Tổng backend | **894 passed, 1 skipped, 56 subtests passed** |
| Frontend reports và meetings | **12 passed** |

Skip thuộc kiểm tra symlink Windows cần quyền hệ điều hành. Kiểm tra junction Windows cho report vẫn chạy và đạt. `compileall` backend/smoke và `node --check` hai file JS chính đạt.

Phạm vi bao gồm URL hợp lệ/không hợp lệ, migration, API/CLI idempotency, T01→L01→A01, CI A02→T02→L01, local A01 fail→A02→cùng checkpoint A01, intake backlog cũ, stale source/intent/reappointment, local clarification và adapter read_write tương thích.

Report được kiểm tra auth/scope, HTML escape, redaction, atomic manifest, ZIP sau interruption, chặn symlink/junction xuyên dự án và bằng chứng checks khi lỗi trước artifact. Poison writers/transport làm test thất bại nếu đi vào GitHub mutation. Kiểm chứng độc lập phát hiện và đã sửa lỗi Windows junction, thiếu bằng chứng khi commit local lỗi và tạo provenance nội bộ ngoài chế độ cho phép; không còn finding sau kiểm tra lại.

## Codex CLI, Git và pytest thật

Lệnh tái lập dùng thư mục QA mới:

```powershell
.\dw.ps1 -m scripts.smoke_read_only --directory ABSOLUTE_NEW_WRITABLE_DIRECTORY
```

Lượt cuối tại `data/qa-ro27-local-final` dùng repo cart local riêng, test case có xác nhận của Work Assigner do controller ghi nhận, Codex CLI thật sửa automation và pytest thật chạy đạt. `result.json` ghi `real_codex=true`, `real_git_and_pytest=true`, `publication=local`, `test_status=passed`, `github_mutations=0`, `email_sent=false`. Không có push/PR/comment/issue hoặc fork. Sau review/hoàn tất phần việc local, report MD/HTML/ZIP được tạo; hồ sơ vẫn ghi chưa verified nếu chưa được xác minh.

Transport GitHub của smoke là facade local có guard cấm mutation. Đây là kiểm chứng executor thật trên fixture QA, chưa phải nghiệm thu repo/framework dự án khách hàng.

## Browser QA và demo đang chạy

Server QA riêng `127.0.0.1:18774`, background tắt, dùng DB của smoke. Browser tạo dự án với `https://github.com/QTrieu0610/tieru-agent`, xác nhận API lưu `QTrieu0610/tieru-agent`, mode read_only và UI hiển thị đúng. Tắt theo dõi ở dự án QA này; không đọc hay ghi repo thật.

Browser tải thành công ZIP dự án và MD/HTML/ZIP từng job. Đọc lại ZIP xác nhận có report/manifest, patch, test passed, publication local và verified false. Không có JS page errors. Screenshot desktop 1440px và mobile 390px đã xem trực quan; mobile không tràn ngang, dialog và nút tải sử dụng được.

Ba Mermaid trong README đã parse/render; hai sơ đồ read-only được xuất SVG tại `docs/assets/read-only-team-flow.svg` và `read-only-testing-loop.svg`. Sơ đồ vòng test đã xem trực quan sau điều chỉnh nhãn/khoảng cách.

Demo chính đã khởi động lại ở `http://127.0.0.1:8765`; health `status=ok`, `ui_demo=true`, `mail_enabled=false`. Fresh browser login bằng tài khoản local đạt, không có JS lỗi. Database demo vẫn có 0 dự án ở thời điểm kiểm tra; không đưa project/issue QA vào dữ liệu của người dùng. Giữ nguyên tài khoản, credential và cấu hình tunnel. Browser/server QA được đóng sau kiểm chứng; demo chính giữ chạy.

Evidence QA local nằm ngoài source tại `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/`: `ro27rest-final.log`, `ro27rest-final.xml`, ảnh `ro27-report-desktop.png`, `ro27-report-mobile.png`, `ro27-loop-diagram-final.png`, `ro27-job-report.*` và `ro27-project-reports.zip`. Thư mục fixture Git nằm tại `data/qa-ro27-local-final`, được loại khỏi Git.

## Giới hạn còn lại

Chưa có repo dự án thực được PM gán để kiểm chứng quyền đọc, framework, commands, test data và môi trường thực tế. Repo riêng tư cần backend GitHub CLI có quyền đọc phù hợp. Không mở quyền ghi chỉ để dùng Testing. Runtime AI vẫn tuần tự, mail demo tắt và cuộc họp chỉ chat. Intent đã thử ghi từ cấu hình legacy vẫn chờ người có trách nhiệm đối soát.
