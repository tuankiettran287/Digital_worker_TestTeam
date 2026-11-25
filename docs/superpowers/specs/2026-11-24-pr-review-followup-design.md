# A01 tự theo dõi và xử lý GitHub PR review

Tiếp tục kế hoạch nhân viên số chủ động, khép vòng sau khi A01 tạo PR. Chức năng hiện có đã xử lý feedback nội bộ, chạy test và cập nhật cùng nhánh/PR. Đợt này nối review GitHub vào cùng cơ chế, không yêu cầu người dùng chép nhận xét hoặc nhập lệnh cho từng lượt sửa.

## Lựa chọn triển khai

Dùng service nền và chu kỳ theo dõi dự án hiện có. Poll REST GitHub cho các PR do A01 đã tạo, giữ binding repo/base/head/operation. Webhook cần endpoint public và cấu hình GitHub App, chưa phù hợp pilot local chưa gán repo thật. Đây là lựa chọn triển khai trong phạm vi được người dùng yêu cầu tiếp tục.

## Quyền và dữ liệu review

Thêm `automation.monitor_reviews=true`, `automation.reviewers=[]`. Mặc định nhận formal review `CHANGES_REQUESTED` từ OWNER/MEMBER/COLLABORATOR loại User; PM có thể chỉ định thêm GitHub username tin cậy. Nội dung issue/comment hoặc username do mô hình tạo không cấp quyền. Chỉ lấy inline comments thuộc review đó và do cùng reviewer viết. `COMMENTED`, pending review, reply từ người khác và nội dung bot không được mặc định kích hoạt thực thi.

Đọc PR, reviews và review comments qua native gh, phân trang có giới hạn rõ ràng. Kiểm tra số PR, repo head/base, SHA, URL, kiểu dữ liệu và kích thước; che secret trong nội dung. Tài liệu API chính thức tham chiếu [reviews](https://docs.github.com/en/rest/pulls/reviews) và [review comments](https://docs.github.com/en/rest/pulls/comments).

## Theo dõi và bàn giao

- Persist từng review ID + fingerprint nội dung/inline, trạng thái và batch feedback. Nhiều yêu cầu mới của cùng một lần poll gộp thành một lượt sửa; polling/restart không tạo lượt trùng.
- Review phải thuộc current head hoặc commit A01 đã công bố trong lịch sử của chính job. Không nhận commit lạ hoặc PR có head bị người khác đẩy ngoài checkpoint; báo cần đối soát.
- Feedback được đưa vào queue của cùng A01 job, dùng CodeContext và command pipeline hiện có, cập nhật cùng PR. Reviewer request đang chờ chưa được thực thi có thể được gộp hoặc thu hồi nếu review bị dismiss/approve.
- Không thay claim của việc đang chạy. Review đến trong lúc A01 đang sửa được lưu chờ lượt sau, giữ đủ ngữ cảnh review gốc; không bỏ nhận xét mới chỉ vì A01 vừa công bố commit khác.
- Trước push/cập nhật PR/hoàn tất, kiểm tra lại quyền, nguồn test và các review đã cấp quyền cho lượt sửa. Review đã rút hoặc bị thay đổi không được tiếp tục công bố dựa trên snapshot cũ. Thay đổi khi đã có patch/commit giữ bằng chứng và báo đối soát thay vì reset hoặc force push.
- Chấp thuận review, merged hoặc closed được ghi nhận và thông báo; không tự merge. Chấp thuận của một reviewer không được mô tả là đã thỏa mọi branch protection.

## UI và giới hạn

Project form có toggle theo dõi review và danh sách reviewer bổ sung. Job detail hiển thị tình trạng theo dõi, lần đọc gần nhất, reviewer, số yêu cầu chờ, lỗi và liên kết review. Hành vi mẫu tiếp tục local, theo dõi bị tắt/pause/rebind thì không xếp việc mới.

Chưa có repo thật, nên xác minh native API bằng fake transport và workflow bằng Git/test process thật. Đợt kế tiếp dự kiến nối A02 với GitHub Actions run/log; không gộp phần đó vào phạm vi PR review này.
