# Sáu Digital Worker chủ động phối hợp

Yêu cầu hiện hành của người dùng là mở rộng luồng tự theo dõi, xử lý và bàn giao của Bug Writer cho cả sáu DW. AI dùng Codex CLI; repo, framework và người phụ trách do PM gán theo dự án. Thiết kế này kế thừa runtime hiện có và quyền tác nghiệp đã được giao trong hội thoại.

## Phương án thực hiện

Tiếp tục dùng một runtime theo dõi GitHub và một sổ bàn giao bền vững. Codex tạo nội dung và quyết định chuyên môn có cấu trúc; runtime kiểm tra quyền và thực hiện bàn giao. Đây là lựa chọn triển khai của người xây dựng, giữ được cơ chế chống lặp, đối soát và kiểm tra nguồn hiện có. Tạo sáu tiến trình độc lập sẽ làm trùng xử lý và khó kiểm soát chuỗi bàn giao; chỉ ghép prompt sẽ không đáp ứng việc tự tác nghiệp.

## Trách nhiệm và tuyến mặc định

| DW | Chủ động nhận | Xử lý và bàn giao |
| --- | --- | --- |
| T01 | Story/requirement hoặc yêu cầu sửa test từ L01 | Thiết kế test → L01 review test case |
| L01 | Intake, bug đã chuẩn hóa, bản test, kế hoạch M01, daily | Review test được chấp thuận → A01; cần sửa → T01; triage có căn cứ → DW chuyên môn; kết quả cuối → Validator |
| A01 | Test đã được duyệt; sửa automation từ A02/L01 | Soạn script theo framework đã gán → Validator automation |
| A02 | Backlog automation/build/test fail | Bug sản phẩm có căn cứ → T02; lỗi script/flaky có căn cứ → A01; hạ tầng/chưa rõ → Validator |
| T02 | Bug mới hoặc bug A02/L01 chuyển | Chuẩn hóa issue → người/DW cấu hình trong dự án, mặc định L01 |
| M01 | Release/test plan và rà soát tuần | Kế hoạch, coverage/risk → L01 để lập phạm vi công việc tiếp |

PM có thể đổi tuyến từng vai trò sang DW hoặc GitHub username. Tuyến tự động dùng kết quả chuyên môn trong allowlist, không nhận recipient tùy ý từ nội dung issue. Tuyến cuối là Validator được bổ nhiệm khi không có bước DW phù hợp. Người nhận nội bộ có inbox và tự xác nhận tiếp nhận/hoàn tất; DW tự nhận từ queue và ghi nhận tiến độ.

## Hợp đồng kết quả và chất lượng

Mở rộng JSON kết quả với `team_decision.outcome` và `team_decision.reason`. Kết quả cũ bốn trường vẫn đọc được. L01 chỉ cho A01 nhận test đã được review khi outcome là `approve`, có lý do và tham chiếu bằng chứng; nguồn review và artifact được ghi vào payload. Không gắn quyết định này thành phê duyệt của con người. A01 sửa automation phải có bằng chứng và được đánh dấu maintenance, không giả làm test đã được duyệt. Thiếu framework hoặc đầu vào bắt buộc vẫn là needs_input và thông báo đúng người.

## Tác nghiệp và độ bền

T02 tiếp tục cập nhật vùng report do hệ thống quản lý trong issue. Các DW khác đăng kết quả bằng comment có operation marker, không làm đổi nội dung nguồn và không gây vòng phát hiện lại. Human GitHub route thực hiện assign bổ sung, bảo toàn assignee hiện có. Công việc định kỳ không gắn một issue cụ thể bàn giao vào inbox nội bộ. Không tạo/merge PR hay chạy test thực tế trong đợt này; A01 bàn giao script draft và kế hoạch xác minh.

Mỗi effect có outbox, snapshot nguồn gốc, worker/project version, bounded retry và kết quả xác nhận. Bàn giao local và kết thúc việc nguồn là một transaction. Receipt theo dõi đã gửi, DW bắt đầu, hoàn tất hoặc human tiếp nhận. Thay repo, sửa/đóng nguồn, pause, thay bổ nhiệm hoặc thu hồi quyền phải được kiểm tra trước từng effect và trước local finalize. Mọi artifact trong chuỗi giữ root source cùng provenance.

Tối đa 8 bước mỗi chuỗi, tối đa 2 vòng sửa test. Chuyển lại DW đã có trong chuỗi chỉ cho cặp T01/L01 trong giới hạn sửa. Chu trình cấu hình khác, quyết định không rõ và quá giới hạn chuyển tới Validator với lý do. M01/daily có fingerprint snapshot để không phát sinh vô hạn. Theo dõi cả lỗi delivery và công việc kẹt, tránh gắn completed trước khi bàn giao được xác nhận.

## Kiểm chứng

Chạy end-to-end bằng GitHub fake cho cả sáu, chuỗi story→review→automation, failure→bug→triage, revise vòng hữu hạn, route người, pause/rebind/source change, restart/lost response, idempotent comments và inbox. Một lượt smoke dùng Codex CLI thật với GitHub fake. Chưa có repo thật để xác minh ghi GitHub ngoài môi trường fake.
