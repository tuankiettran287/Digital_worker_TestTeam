# Vận hành đội DW bằng service nền và email

Yêu cầu: thiết kế lại vòng hoạt động 7 DW khả thi, tự chạy, email gửi đúng người được assign. Không phát triển thêm UI. Pilot Gmail; Outlook ở giai đoạn sau. Admin nhập email theo tài khoản sau, không hardcode sender/recipient.

## Luồng vận hành

1. PM/admin khai báo dự án, repo/framework, 7 bổ nhiệm và địa chỉ email qua CLI/cấu hình.
2. Service quan sát Issues, CI, PR review và lịch; lưu sự kiện/nguồn, nhận hoặc cập nhật hồ sơ vấn đề gốc.
3. L01 review/triage điều phối, M01 lập kế hoạch/risk, T01 thiết kế test, A01 thực hiện automation, A02 phân tích fail, T02 chuẩn hóa/công bố bug. P01 tổng hợp tiến độ, blocker, việc chờ người và báo người quản lý.
4. Mỗi DW: đọc inbox/nguồn/skill/kế hoạch → thực hiện → kiểm tra bằng chứng → bàn giao → theo dõi kết quả. `job.completed` chỉ hoàn tất phần việc; hồ sơ vấn đề gốc vẫn mở cho đến xác nhận kết quả cuối.
5. Bộ theo dõi hồ sơ cập nhật working/waiting_human/blocked/awaiting_verification. Kết quả chỉ đóng bởi người có trách nhiệm với ghi nhận xác minh và evidence; không dùng việc tạo issue/PR hoặc gửi email làm bằng chứng đã giải quyết vấn đề.
6. Khi chưa đạt, hồ sơ giữ trách nhiệm và lịch sử để mở vòng tiếp theo. Vòng tự sửa của A01 và review T01/L01 dùng giới hạn hiện có. Các vòng mới cần bảo toàn cùng PR/nguồn; không bỏ cơ chế chống lặp chỉ để cho DW gọi qua lại. Việc tiếp tục chưa được tự động hóa đầy đủ được báo đúng người, không đánh dấu đã xong.
7. Kết quả và blocker cấp hồ sơ đi vào báo cáo P01 và rà soát M01; phản hồi được lưu và đưa vào ngữ cảnh vòng sau. Kiến thức chỉ lấy từ kết quả đã duyệt, không tự sửa skill từ log.

## Quyết định triển khai

Tái sử dụng runtime, durable queue/outbox và nguồn GitHub. Thêm hồ sơ việc gốc tách trạng thái job, mail outbox, P01 và entrypoint/CLI headless. Không viết lại thành7 daemon độc lập; không gắn email vào request UI. Cách này giữ được idempotency, claim và kiểm tra nguồn hiện có.

Email là kênh thông báo có đủ ngữ cảnh/hành động: người nhận, DW, dự án, lý do, việc cần làm, bằng chứng và link GitHub hoặc lệnh CLI. Không bắt mở dashboard. Phản hồi nghiệp vụ hiện qua GitHub: sửa dữ kiện issue hoặc review PR; CLI cho retry, receipt, xác nhận kết quả hồ sơ. Pilot chưa tự đọc lệnh từ email reply.

## Hợp đồng email

- Admin nhập `users.email`; tài khoản chưa có mail vẫn làm việc bình thường. Không lấy recipient từ nội dung model/issue/log. Người nhận từ receipt/validator/escalation/technical owner được phân công và còn quyền dự án.
- Gửi khi có việc chờ người, thiếu đầu vào, ngoại lệ cuối cùng, nguồn thay đổi cần xử lý, quá hạn, PR review thay đổi và báo cáo P01. Bàn giao DW→DW không mặc định gửi từng bước cho người.
- Mail outbox lưu audit cursor, recipient user, nội dung, Message-ID, trạng thái, retry/lease và lỗi an toàn. Thiếu mail/config giữ chờ, không ghi sent. Spool `.eml` là kiểm chứng local, trạng thái riêng.
- Gmail adapter SMTP STARTTLS587/TLS465, tài khoản gửi và app password từ biến môi trường; không đưa credential vào DB, logs hay Codex. Gmail chưa cấu hình không kết nối mạng. Outlook thay adapter sau, giữ nguyên outbox/recipient.
- Timeout và bounded retry cho lỗi chắc chắn trước DATA. Persist `sending` ngay trước DATA qua callback; crash/lost response sau đó là uncertain, không tự gửi lại. SMTP accepted chỉ là máy chủ nhận, không khẳng định người đã đọc. Admin đối soát trước retry uncertain.

## Phạm vi kiểm chứng

Offline Gmail SMTP fake/TLS, mẫu MIME tiếng Việt, redaction/header validation; routing/authorization/email đổi/recipient chưa cấu hình; restart và ambiguous DATA. Headless một vòng không mở HTTP/UI; mẫu config, CLI set-email/status/retry/receipt/case verify. Test hồ sơ không đóng vì bàn giao, đọc báo cáo có evidence. Chưa có tài khoản Gmail/recipient thật, không gửi mail live trong mốc này.
