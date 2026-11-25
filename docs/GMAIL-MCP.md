# Gmail MCP cho đội Digital Worker

Daemon DW sở hữu MCP client và tự khởi động Gmail MCP server qua stdio khi cần gửi thông báo. Không cần mở Codex, Gmail hoặc giao diện dự án trong lúc vận hành. Bảy DW cùng dùng hàng đợi thông báo; người nhận lấy từ tài khoản của người đang được phân công.

## Cách kết nối

`DW event → email_outbox → kiểm tra phân công/email → MCP initialize/list tools → gmail_status → xác minh collaborator repo → đối chiếu lại phân công/repo/username/email → lưu intent → gmail_send_message → Gmail API → receipt`

Ba tool đi kèm dự án là `gmail_status`, `gmail_send_message` và `gmail_get_receipt` (chỉ đọc sổ gửi local). Kênh gửi này dùng OAuth Gmail API, không dùng SMTP App Password. Connector Gmail trong ứng dụng Codex là một kết nối khác và không cần cho daemon.

Remote Gmail MCP của Google hiện mô tả chức năng đọc thư, tạo draft và quản lý nhãn. Để thực hiện việc gửi tự động trong phạm vi yêu cầu, dự án cung cấp MCP server gửi thư riêng, dùng endpoint `users.messages.send` chính thức. Không gọi draft là thư đã gửi. Xem [Google Gmail MCP](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) và [messages.send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send).

## Admin thiết lập một lần

Chưa cần cố định mailbox lúc triển khai code. Khi có mailbox pilot:

1. Tạo Google Cloud project, bật Gmail API, cấu hình OAuth consent và tạo OAuth client loại **Desktop app**. Nếu ứng dụng External đang Testing, thêm mailbox vào test users. Tải client JSON về thư mục riêng của admin, ngoài repo.
2. Cấp quyền bằng CLI `app.gmail_setup authorize` với client file và token file. Lệnh này là bước đăng nhập Google một lần; daemon không thực hiện bước tương tác này. Chỉ cấp quyền gửi Gmail và xác nhận email chủ tài khoản, không cần quyền đọc mailbox.
3. Điền cấu hình `.env`, kiểm tra bằng `app.gmail_setup check`, cấu hình email nhân sự bằng `worker_cli set-email`, rồi restart worker.

Ví dụ đường dẫn minh họa dưới đây không chứa tài khoản hoặc credential thật:

```powershell
.venv\Scripts\python.exe -m app.gmail_setup authorize --client-file C:/DW-secrets/gmail-client.oauth.json --token-file C:/DW-secrets/gmail.token.json
```

```dotenv
DW_MAIL_MODE=gmail_mcp
DW_MAIL_FROM=<mailbox vừa được cấp quyền>
DW_GMAIL_MCP_TOKEN_FILE=C:/DW-secrets/gmail.token.json
DW_GMAIL_MCP_LEDGER_DIR=F:/Digital_worker/data/gmail-mcp
DW_MAIL_TIMEOUT_SECONDS=20
```

```powershell
.venv\Scripts\python.exe -m app.gmail_setup check
.venv\Scripts\python.exe -m app.worker_cli --actor admin set-email --user lead --email <email-của-lead>
.venv\Scripts\python.exe -m app.worker_cli --actor admin set-github-login --user lead --login <github-username-của-lead>
.\stop-worker.ps1
.\start-worker.ps1
.venv\Scripts\python.exe -m app.worker_cli --actor admin mail status
```

`check` không gửi thư. Google refresh token cho phép chạy nền; quyền bị thu hồi hoặc cấu hình OAuth hết hiệu lực sẽ đưa thông báo về trạng thái chờ cấu hình. Với OAuth External ở Testing, refresh token có thể hết hạn sau 7 ngày; cấu hình trạng thái ứng dụng phù hợp khi đưa vào sử dụng lâu dài. Xem [OAuth offline access](https://developers.google.com/identity/protocols/oauth2/web-server#offline) và [refresh token expiration](https://developers.google.com/identity/protocols/oauth2#expiration).

Token không đưa vào chat, Git, prompt hoặc argv. File token được lưu riêng với quyền hạn chế; các biến Gmail/mail/operator không được truyền cho Codex, Git và test subprocess. Trên máy pilot, chạy worker dưới tài khoản dịch vụ được admin quản lý; cùng một OS user vẫn có quyền truy cập file được cấp cho user đó.

## Điều gì tự động xảy ra

Người nhận phải là người đang được phân công **và** collaborator của repo đang gán cho dự án. Admin liên kết tài khoản nhân sự với GitHub username bằng `set-github-login`; mapping username là duy nhất không phân biệt hoa thường. Dùng `--login ""` để bỏ liên kết. Email vẫn do admin nhập, không suy đoán từ GitHub username/commit và không dùng địa chỉ `noreply`. Không gửi đồng loạt toàn bộ thành viên hoặc gửi quản lý ngoài repo.

Ngay trong preflight, runtime gọi `GET /repos/{owner}/{repo}/collaborators/{username}` qua GitHub CLI đã xác thực, chỉ nhận HTTP 204 là có quyền. Thành viên qua team hoặc quyền tổ chức được endpoint xác nhận cũng hợp lệ; repo public không làm mọi GitHub user thành người nhận hợp lệ. GitHub credential phải truy cập được endpoint kiểm tra: GitHub App/fine-grained token cần Metadata read; tài khoản xác thực cần push access theo tài liệu endpoint. Xem [GitHub collaborator check](https://docs.github.com/en/rest/collaborators/collaborators#check-if-a-user-is-a-repository-collaborator).

Thiếu repo/username, người nhận không là collaborator, lời mời chưa có hiệu lực, hết quyền API hoặc lỗi mạng: thư giữ `waiting_membership`, tự thử lại sau 60 giây. Không fallback sang email người khác. Sau khi được add và admin hoàn tất liên kết, thư còn hiệu lực tự gửi ở lượt kế tiếp. Bỏ quyền chặn các lượt gửi tiếp theo; thư Gmail đã nhận không thể thu hồi bằng kiểm tra này. Có khoảng đua ngắn nếu quyền GitHub bị thu hồi sau khi GitHub trả lời và trước khi Gmail nhận thư.

Khi DW cần bổ sung dữ kiện, bàn giao cho người thật, cần review, có lỗi vận hành hoặc có kết quả cần xác minh, outbox lấy email hiện tại của người chịu trách nhiệm. Nếu bàn giao tới một DW khác, hệ thống giao việc nội bộ; không tạo địa chỉ email giả cho DW.

Ngay trước khi gọi tool gửi, runtime kiểm tra lại phân công và email. Thay đổi người được giao khi thư đang chờ sẽ hủy hoặc lập lại thông báo theo phân công hiện hành. Thiếu email giữ `waiting_address`; thiếu OAuth giữ `waiting_configuration`. Thư mẫu UI không được gửi.

Gmail chấp nhận thư được ghi `accepted`, kèm receipt của provider; điều này không chứng minh người nhận đã đọc. Khi đang gửi, chưa rõ kết quả hoặc đã accepted, Message-ID gắn cố định với nội dung và envelope. Server lưu ledger bền vững trước khi gọi Gmail; gửi lặp cùng thư đã accepted trả lại receipt cũ. Nếu ledger xác nhận chắc chắn chưa gửi (`retry_allowed`), lần thử tiếp theo được cập nhật email/nội dung dưới khóa transaction và giữ cùng sender. Nhờ vậy admin sửa email sai sau lần bị Gmail từ chối sẽ không làm mất thông báo.

Khi PM đổi repo của dự án, thư chưa gửi của job thuộc repo cũ bị hủy, kể cả job đã completed; evidence cũ không dùng quyền thành viên ở repo mới để được gửi. GitHub được kiểm tra với timeout riêng, không chiếm thời gian I/O của MCP. Mapping hỗ trợ managed username có dấu gạch dưới như `name_shortcode`.

## Khi chưa rõ thư đã gửi hay chưa

Mất kết nối sau send intent tạo trạng thái `uncertain`. Không tự retry vì có thể Gmail đã nhận thư. Admin đối chiếu Gmail bằng Message-ID trong ledger. Nếu xác nhận chưa gửi, dùng `gmail_setup resolve` với ghi chú và `--confirmed-not-sent`, sau đó `worker_cli mail retry` với cùng xác nhận. Nếu tìm thấy thư đã gửi, dùng `gmail_setup resolve --gmail-message-id` với mã Gmail thật, rồi `worker_cli mail reconcile --id MAIL_ID --note "Đã đối soát"`; bước này chỉ đọc receipt khớp bytes và envelope, không gọi gửi lại.

Các lệnh cụ thể và tham số có thể xem bằng:

```powershell
.venv\Scripts\python.exe -m app.gmail_setup --help
.venv\Scripts\python.exe -m app.gmail_setup resolve --help
.venv\Scripts\python.exe -m app.worker_cli --actor admin mail status
```

Không xóa ledger để ép gửi lại. Không có bảo đảm exactly-once qua mạng khi provider không hỗ trợ idempotency key; giữ uncertain là cách tránh gửi trùng ngoài ý muốn.

## Kiểm chứng triển khai

Các kiểm thử dùng MCP SDK và stdio thật với Gmail provider giả để kiểm tra từ outbox tới tool và receipt, không gửi email ra ngoài. Google OAuth/Gmail thực tế chỉ được xác nhận sau khi admin cấp mailbox và quyền tương ứng. Outlook có thể bổ sung transport sau, giữ nguyên outbox và phân công.
