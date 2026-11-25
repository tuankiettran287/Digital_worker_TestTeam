# Gmail MCP trực tiếp trong runtime DW

Yêu cầu được thực thi: bảy DW tự gửi thông báo cho người được phân công khi chạy nền. Admin cấu hình mailbox và email nhân sự sau; không cần mở UI, không hardcode người nhận.

## Quyết định triển khai

Runtime dùng MCP Python SDK 2.3.0, kết nối stdio tới Gmail MCP server đi kèm dự án. Server gọi Gmail API `users.messages.send` bằng OAuth có offline refresh token. Đây là lựa chọn triển khai của người xây dựng trong phạm vi yêu cầu đã được giao.

Đã cân nhắc: SMTP hiện có không đáp ứng yêu cầu MCP; connector trong Codex không cấp kết nối cho daemon; remote Gmail MCP của Google hiện công bố đọc thư/tạo draft, chưa đủ cam kết gửi tự động. Vì vậy server gửi thư riêng là đường triển khai kiểm chứng được. Không tự động fallback sang SMTP.

## Luồng

DW tạo sự kiện → outbox bền vững → kiểm tra phân công/email hiện tại → MCP initialize/list tools/status → lưu send intent → gọi `gmail_send_message` → Gmail API → lưu accepted + mã Gmail. Thư không có địa chỉ hoặc cấu hình vẫn chờ, không làm hỏng công việc DW.

Mỗi kết nối có ba tool: `gmail_status`, `gmail_send_message` và `gmail_get_receipt` (đọc receipt local, không gửi). Tool gửi nhận `raw`, `sender`, `recipient`, `message_id` (MIME base64url, một người nhận). Server kiểm tra lại header/envelope, Message-ID, kích thước và mailbox đã xác thực. Không gửi cc/bcc, không đọc thư, không để mô hình chọn địa chỉ/tool tùy ý.

## Bảo đảm vận hành

- OAuth thiết lập một lần qua CLI; daemon chỉ refresh token, không khởi động trình duyệt hoặc HTTP UI.
- Token nằm ở file riêng, không trong chat, argv, log hoặc child environment của Codex/repo/test. Gmail MCP child chỉ nhận biến hệ thống tối thiểu và đường dẫn cấu hình cần thiết.
- Server ghi SQLite ledger theo Message-ID và hash của payload trước Gmail POST. Accepted trả lại cùng receipt; payload khác bị từ chối khi intent/uncertain/accepted. Chỉ state retry_allowed (lỗi chắc chắn chưa gửi hoặc admin xác nhận chưa gửi) mới cho phép cập nhật nội dung/envelope dưới khóa transaction, cùng sender đã xác thực. Gián đoạn sau intent giữ uncertain. Không hứa exactly-once khi provider không hỗ trợ idempotency key.
- Gmail lỗi xác định trước khi chấp nhận có thể retry theo outbox; mất phản hồi sau send intent phải đối soát, không tự gửi trùng. Ledger có CLI đối soát rõ ràng, có ghi chú/audit, trước khi admin cho phép retry outbox.
- Nếu đối soát xác nhận đã gửi, `worker_cli mail reconcile` chỉ đọc receipt khớp bytes/envelope rồi chuyển outbox uncertain thành accepted, không gọi lại send và không yêu cầu khai sai rằng chưa gửi.
- Chỉ `accepted` có provider ID hợp lệ mới là Gmail đã nhận; draft/spool/check không được báo là đã gửi.
- Không có mailbox/OAuth thật trong phiên này: kiểm thử giao thức MCP thật với Gmail provider giả, để live activation ở trạng thái chờ cấu hình.

## Kiểm chứng

Test config/allowlist, callback trước mutation, thu hồi phân công, token refresh/identity, MIME/header injection, API rejection/timeout, ledger replay/conflict/uncertain, MCP subprocess thật và outbox headless. Chạy regression và restart daemon sau khi pass; không gửi mail thật khi chưa có cấu hình.

Nguồn: [Gmail MCP](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server), [messages.send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send), [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/).
