# Người nhận email thuộc repo dự án

Theo yêu cầu người dùng, thông báo của cả 7 DW chỉ được gửi tới người đang được phân công và là collaborator của repo GitHub đang gán cho dự án. Thành viên qua team hoặc quyền tổ chức được GitHub xác nhận cũng hợp lệ; người chỉ xem repo public hoặc chỉ được mời chưa chấp nhận không tự được coi là thành viên. Không broadcast toàn bộ repo, không gửi sang quản lý dự phòng ngoài repo.

Admin liên kết mỗi tài khoản nhân sự với một GitHub username duy nhất, giữ email do admin cấu hình. Không suy đoán email từ username hoặc commit. Kiểm tra collaborator bằng GitHub API ngay trong preflight trước intent gửi, ngoài transaction SQLite, rồi đối chiếu lại claim, phân công, repo, username và email trước khi ghi `sending`.

Thiếu repo/username, GitHub từ chối hoặc không thể xác minh: giữ `waiting_membership`, thử lại sau 60 giây; không gọi gửi, không đánh dấu uncertain. Bổ sung quyền sau đó sẽ cho phép gửi thông báo còn hiệu lực. Thay đổi cấu hình trong lúc kiểm tra phải kiểm tra lại ở lượt sau. Không cache kết quả cho lần gửi sau. Việc thu hồi quyền từ xa sau khi GitHub đã trả kết quả vẫn có một khoảng đua ngắn không thể khóa cùng giao dịch Gmail.

## Lựa chọn triển khai

Kiểm tra trực tiếp từng người nhận phù hợp với yêu cầu và không tạo danh sách thành viên bị cũ. Đồng bộ toàn bộ collaborator tạo thêm cache và phân trang không cần thiết; danh sách email thủ công không chứng minh được quyền GitHub. Chọn kiểm tra trực tiếp, giữ outbox và MCP hiện hữu.

Không thay đổi việc phân công, quyền thao tác nội bộ hay receipt của thư đã gửi. Thiếu mailbox/OAuth/email/repo thật vẫn chờ admin cấu hình, không hardcode.

Kiểm tra GitHub có timeout riêng, không tiêu thụ ngân sách I/O của MCP; MCP vẫn giới hạn thời gian gửi và đọc receipt. Job giữ snapshot `project_repo`; thông báo của job cũ, kể cả đã completed, không được dùng quyền của repo thay thế để gửi evidence. Username cho phép dạng managed user `name_shortcode` trên github.com (tối đa 39 ký tự).
