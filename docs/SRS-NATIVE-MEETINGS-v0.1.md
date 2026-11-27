# SRS bổ sung — Phòng họp DW trong workspace

Ngày: 27/11/2026. Phạm vi: bản thử nghiệm bằng chat, tích hợp vào DW Workspace hiện tại. Codex CLI cung cấp phần suy luận. Không tích hợp nền tảng họp bên ngoài hoặc âm thanh trong mốc này.

## Mục tiêu và tác nhân

Con người mời DW đang được bổ nhiệm vào cuộc họp của dự án, nêu agenda, trao đổi theo chuyên môn và xác nhận việc sau cuộc họp. Danh tính DW giữ nguyên giữa công việc và cuộc họp.

| Tác nhân | Trách nhiệm trong cuộc họp |
| --- | --- |
| Chủ trì / Owner / Work Assigner có quyền dự án | Tạo phòng, chọn DW, mở vòng, ghi biên bản và xác nhận quyết định/việc giao |
| Thành viên có quyền dự án | Đọc agenda, lịch sử và gửi câu hỏi/ý kiến |
| M01 | Nêu phạm vi, coverage, ưu tiên và rủi ro |
| L01 | Nêu thiếu sót, điểm cần review, phối hợp và người cần xử lý |
| T01 | Nêu tình huống kiểm thử, acceptance criteria, test data và ca biên |
| T02 | Nêu khả năng tái hiện bug, thông tin còn thiếu và chất lượng evidence |
| A01 | Nêu khả năng automation, framework và điều kiện triển khai |
| A02 | Nêu giả thuyết nguyên nhân, evidence phân biệt và cách kiểm chứng |
| P01 | Nêu blocker, cam kết, deadline và điểm cần người quyết định |

## Yêu cầu chức năng

| Mã | Yêu cầu |
| --- | --- |
| MT-01 | Phòng thuộc một dự án; lưu tiêu đề, agenda, chủ trì, danh sách DW, trạng thái, vòng và thời điểm. Chỉ chọn DW có bổ nhiệm active trong dự án. |
| MT-02 | Mỗi API kiểm tra phiên, scope dự án và quyền hiện tại. Người ngoài dự án không đọc được phòng hoặc nhắn vào phòng. |
| MT-03 | Con người gửi chat với tên và thời gian; nội dung được lưu trước khi hiển thị thành công. |
| MT-04 | Chủ trì mở một vòng trao đổi. Mỗi DW được chọn có tối đa một lượt trong vòng, chạy lần lượt bằng queue và Codex CLI. |
| MT-05 | DW đọc agenda, framework dự án, bối cảnh vai trò và lịch sử chat có giới hạn; có thể đồng ý, phản biện, đặt câu hỏi hoặc nêu thiếu dữ kiện. Không tạo bằng chứng để lấp chỗ trống. |
| MT-06 | UI thể hiện đúng queued, thinking, contributed, failed hoặc cancelled. Khi lỗi, giữ lý do và cho các DW còn lại tiếp tục nếu phân công còn hợp lệ. |
| MT-07 | Kết thúc vòng thì chờ chủ trì. Tối đa ba vòng/phòng trong pilot; tạo cuộc họp tiếp theo khi cần thảo luận dài hơn. Không tự gọi qua lại vô hạn. |
| MT-08 | Restart/đọc lại không làm xuất hiện hai bản của cùng ý kiến hoặc xếp hai lượt kế tiếp. |
| MT-09 | Pause DW, đổi repo/phân công hoặc kết thúc phòng trong lúc suy nghĩ làm lượt cũ mất hiệu lực; không công bố ý kiến cũ như còn hợp lệ. |
| MT-10 | Chủ trì chỉnh biên bản và quyết định trước khi xác nhận kết thúc. Chat chưa xác nhận không được trình bày như quyết định đã thống nhất. |
| MT-11 | Việc sau họp ghi nội dung, người hoặc DW nhận và deadline. Việc xác nhận cho DW trở thành job bình thường có truy vết cuộc họp; việc của con người được lưu với người chịu trách nhiệm. |
| MT-12 | Xác nhận kết thúc lặp lại cùng dữ liệu không nhân đôi action hoặc job. Người nhận phải có quyền hoặc bổ nhiệm hợp lệ trong dự án. |

## Quy tắc nghiệp vụ

Lượt phát biểu là trao đổi chuyên môn. Nó không duyệt test case, xác minh CI, hoàn tất hồ sơ nghiệp vụ hoặc cho phép merge. A01 chỉ thảo luận trong phòng, không checkout/chạy lệnh/tạo PR từ lượt phát biểu. Action A01 sau họp vẫn cần test case đã duyệt hoặc bằng chứng bảo trì hợp lệ và các guard thực thi hiện có.

Lượt thảo luận không tạo hồ sơ vấn đề gốc và không cộng vào số job nghiệp vụ trên dashboard/danh mục dự án. Action được xác nhận là công việc thật nên chịu queue, review, SLA và trách nhiệm thông thường.

Mô hình không tự thêm người nhận hay thay đổi quyền. Nội dung chat không được dùng làm lệnh hệ thống. Tạo job từ action cần quyền Owner/Assigner hiện tại, kể cả khi người xác nhận là chủ trì. Người mở từng vòng phải giữ scope dự án; nếu không phải chủ trì còn cần vai trò Owner/Assigner trong lúc xử lý. Gmail và GitHub không bị gọi để công bố nội dung chỉ vì người dùng nhắn trong phòng. Profile demo tiếp tục tắt mail.

## Yêu cầu dữ liệu và UI

SQLite lưu phòng, thành viên, lượt, chat và action. Giới hạn độ dài, số vòng và bối cảnh được kiểm tra tại server. Các dạng credential đã nhận diện được che trước khi lưu/đưa vào mô hình. Bản thử chưa có chính sách retention tự động hoặc lịch họp định kỳ.

Tab **Cuộc họp** có danh sách theo phạm vi, form tạo và phòng chi tiết. Phòng có agenda, người tham gia, chat, trạng thái lượt và biên bản/action. Người đang gõ không bị polling xóa nội dung. Đổi phòng hoặc tài khoản bỏ các response cũ. Đầu ra DW được render bằng text an toàn. UI dùng Fluent + liquid glass và hỗ trợ 390/1024/1440 px.

## Điều kiện nghiệm thu

1. Đăng nhập bằng mật khẩu, tạo phòng ở dự án được cấp và chỉ chọn DW active.
2. Hai DW trả lời nối tiếp bằng Codex CLI; người thứ hai nhận được ý kiến người đầu trong context.
3. Pause/đổi phân công hoặc đóng phòng khi đang chạy không lưu ý kiến mất hiệu lực.
4. Lượt thảo luận không tạo review/artifact nghiệp vụ, PR, email hoặc WorkCase; payload giả không vượt guard A01.
5. Người ngoài dự án bị chặn; người không có quyền chủ trì không mở vòng/kết thúc.
6. Biên bản và action được xác nhận có người nhận/deadline; replay không tạo trùng.
7. Reload/restart giữ lịch sử và trạng thái; không tràn ngang hoặc lỗi JavaScript tại ba kích thước.

Kiểm chứng local và giới hạn tích hợp thực tế được ghi riêng trong `docs/verification`.
