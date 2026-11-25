# SRS bổ sung v0.4 — DW-A02 và công việc phát sinh từ CI

Ngày 25/11/2026. Bổ sung cho SRS và mô hình vận hành hiện có; repo/framework do PM gán theo từng dự án. A02 chịu trách nhiệm theo dõi lỗi CI đến khi bàn giao có xác nhận, không cần người dùng khởi động từng lượt.

## Phạm vi và trách nhiệm

PM cấu hình repo, workflow, người giữ trách nhiệm và chu kỳ. A02 đọc bằng chứng, nhóm triệu chứng/nguyên nhân, nêu giới hạn và bước xác minh. Controller xác định thẩm quyền, nguồn hiện hành và người nhận; Codex CLI trả kết luận chuyên môn. A01 sửa automation và xác minh theo cấu hình dự án. T02 chuẩn hóa lỗi sản phẩm; L01 triage issue đã được công bố. Validator nhận hạ tầng, nguồn chưa xác minh hoặc nguyên nhân chưa đủ căn cứ.

## Yêu cầu chức năng

| Mã | Yêu cầu và tiêu chí chấp nhận |
| --- | --- |
| CI-01 | Khi repo và bổ nhiệm A02 hoạt động, service tự theo dõi không phụ thuộc trình duyệt hoặc lệnh giao việc. Tắt theo dõi giữ checkpoint. |
| CI-02 | PM bật/tắt Actions và giới hạn tối đa 50 workflow ID. Danh sách trống là mọi workflow. Thay phạm vi CI không vô hiệu hóa checkpoint A01 không liên quan. |
| CI-03 | Chỉ nhận run tạo từ thời điểm gán repo hiện tại; A→B→A không dùng pending/lịch sử của lần gán cũ để cấp quyền tác nghiệp. |
| CI-04 | Run completed có conclusion failure/timed_out/action_required/startup_failure tạo một việc A02 mỗi repo/run/attempt. Kết quả khác không mặc định tạo việc. |
| CI-05 | Lưu cursor inclusive, metadata và pending trước khi tiến cursor. Run chưa kết thúc vẫn được theo dõi sau khi cursor tiến. Snapshot lỗi được luân phiên, tối đa 5 lượt/tick. |
| CI-06 | Đọc run trước/sau, jobs theo attempt, xác nhận repo, workflow, SHA và URL. Snapshot không nhất quán không được xếp làm việc. |
| CI-07 | Evidence chứa run/job/bước, commit, attempt, trạng thái log và giới hạn thu thập. Không có log không đồng nghĩa lỗi hạ tầng. Nội dung log không được dùng làm chỉ thị hoặc quyền thực thi. |
| CI-08 | Cung cấp tối đa 10 metadata run/attempt đã quan sát cùng commit/workflow/event/branch để so sánh. Phải nêu chưa xác nhận môi trường/test data giống nhau. Một lần fail không đủ kết luận flaky. |
| CI-09 | automation_issue có căn cứ -> A01; product_bug -> T02; infrastructure/unknown -> Validator. Flaky thiếu lần success so sánh -> Validator. Người nhận theo policy dự án, mô hình không tự chọn tài khoản. |
| CI-10 | Giữ ci_source, ci_evidence và root_ci qua các lần bàn giao. Kiểm tra lại run hiện hành và quyền sau đọc mạng, trước công bố/push. Attempt mới/success thu hồi nguồn sửa cũ. |
| CI-11 | Fork và nguồn PR/gián tiếp chuyển Validator. Pilot tự tác nghiệp từ push/schedule/workflow_dispatch trong cùng repo; A01 còn phải khớp nhánh và commit của checkout với run trước khi viết code. |
| CI-12 | T02 chỉ công bố issue mới sau khi báo cáo đủ dữ kiện. Lưu ý định tạo cùng operation trước POST, sau live preflight; transactional local grant/CAS đóng khoảng kiểm tra cục bộ. |
| CI-13 | Mất phản hồi POST chỉ tìm và xác nhận issue mang marker đúng operation; không gửi POST tạo lại khi chưa biết kết quả. Retry sau giới hạn tiếp tục cùng outbox, không tạo marker mới. |
| CI-14 | Xác nhận title/body/issue/assignee trước hoàn tất. Ghi số issue và fingerprint đã công bố; nội dung/nhãn được người dùng thay đổi vẫn được intake. Nguồn issue và nguồn CI cùng đi tới L01. |
| CI-15 | Pause trong lúc đọc chỉ giữ/chờ tiếp tục; đổi nguồn/quyền thực sự giữ evidence và yêu cầu đối soát. UI hiển thị lỗi và người chịu trách nhiệm. |
| CI-16 | API theo phạm vi project và phiên đăng nhập hiện có. UI desktop/mobile hiển thị trạng thái, run, attempt, commit, bước lỗi và log thu gọn; source text hiển thị nguyên dạng an toàn. |

## Giới hạn tài nguyên và vận hành

Adapter dùng native gh, pin github.com, argv không qua shell. Mỗi lượt đọc Actions tối đa 120 giây; mỗi native request tối đa 30 giây. Giới hạn metadata 1.000 bản ghi mỗi cửa sổ; chia khoảng thời gian tối đa 32 lần khi discovery quá lớn. Giữ cursor nếu khoảng nhỏ nhất vẫn vượt ngưỡng. Lỗi discovery không làm mất pending đã lưu.

Mỗi snapshot tối đa 20 log job lỗi; phản hồi 1 MiB, đoạn log 32.768 ký tự/job, tổng 262.144 ký tự. Loại escape/control và che các dạng credential phổ biến; đây không phải bảo đảm loại hết mọi dữ liệu nhạy cảm. Log hết hạn, bị giới hạn hoặc không có quyền được ghi unavailable/truncated. Yêu cầu gh >=2.97 cho log. Tìm đối soát issue tối đa 50 trang ×100; gặp giới hạn giữ thao tác, không tạo mù.

Tích hợp GitHub là kiểm tra optimistic, không có transaction giữa SQLite và GitHub. Crash sau lưu intent nhưng trước POST có thể cần người phụ trách đối soát; hệ thống không tự đánh đổi bằng cách tạo issue thứ hai. Không tự rerun workflow hoặc merge PR. Service chưa có tự khởi động cùng Windows; dùng script nền theo README.

## Kiểm chứng và điều kiện pilot thật

Các yêu cầu được kiểm tra trong `tests/test_ci_monitor.py`, `tests/test_ci_api.py`, `tests/test_github_actions.py`, `tests/test_github_ci_issues.py` và regression A01. Smoke Codex CLI thật chứng minh hai chuỗi A02→A01→PR và A02→T02→issue→L01 với GitHub facade. Chi tiết và giới hạn xác minh tại `docs/verification/2026-11-25-a02-actions.md`.

Pilot thật cần PM gán repo/framework, xác minh Actions read và các quyền ghi issue/branch/PR hiện có, test data/môi trường, nhánh được sửa, commands và người nhận. Không suy diễn kết quả facade thành xác nhận quyền hoặc hiệu quả trên dự án thật.
