# Vận hành không cần UI

Chạy trong checkout `F:/Digital_worker` đã có `.venv`, Codex CLI đăng nhập và gh có quyền theo dự án. Không cần mở trình duyệt. CLI có xác thực tài khoản và kiểm tra vai trò/phạm vi.

## Khởi động và dừng

Nếu service web cũ đang sở hữu cùng dữ liệu, dừng nó bằng `stop-background.ps1` trước khi chuyển. Chỉ một runtime dùng một thư mục dữ liệu.

```powershell
.\start-worker.ps1
.venv\Scripts\python.exe -m app.worker_cli --actor admin status
.\stop-worker.ps1
```

Script nền chạy hidden, không mở cổng HTTP; log và PID record trong `data/background/worker.*`. Stop xác minh đúng process image, thời điểm tạo và run ID trước khi gửi yêu cầu dừng. Native reads đang chạy có giới hạn nên stop có thể cần chờ. `DW_DATA_DIR` đọc từ environment hoặc `.env`, đường dẫn tương đối tính từ gốc dự án. Sau restart Windows cần chạy script lại.

Kiểm tra cấu hình bằng `python -m app.service --check`; chạy foreground bằng `python -m app.service`, một vòng bằng `--once`. `--check` không tạo token admin mới. Lần chạy service đầu tiên bootstrap token admin tại `data/bootstrap-token.txt` nếu chưa có tài khoản.

## Tài khoản, mail và phân công

Tạo tài khoản người thật bằng `python -m app.manage add-user ...` theo hướng dẫn README. Admin toàn hệ thống gắn email vào tài khoản, không ghi địa chỉ vào skill:

```powershell
.venv\Scripts\python.exe -m app.worker_cli --actor admin set-email --user lead --email lead@example.com
.venv\Scripts\python.exe -m app.worker_cli --actor admin set-github-login --user lead --login github-lead
.venv\Scripts\python.exe -m app.worker_cli --actor admin configure-project --file configs/project.example.json
```

File mẫu chưa có repo/lệnh test thật; đổi tên dự án, repo, framework, người phụ trách và commands trước khi dùng. Sau khi tạo, ghi `id` dự án vào bản cấu hình vận hành để lần sau cập nhật cùng dự án. Appointment không đổi sẽ không bị bổ nhiệm lại. Cấu hình lỗi rollback toàn bộ project/appointments.

Tài khoản admin trên máy dùng `bootstrap-token.txt` mặc định. Người khác chỉ định `--token-file PATH` hoặc biến `DW_OPERATOR_TOKEN`; `--actor` phải khớp tài khoản của token. Token không đặt trong argv hay email. Ví dụ:

```powershell
.venv\Scripts\python.exe -m app.worker_cli --actor lead --token-file C:/secure/lead.token receipts
.venv\Scripts\python.exe -m app.worker_cli --actor lead --token-file C:/secure/lead.token job --id JOB_ID
.venv\Scripts\python.exe -m app.worker_cli --actor lead --token-file C:/secure/lead.token receipt --id RECEIPT_ID --action accept
.venv\Scripts\python.exe -m app.worker_cli --actor lead --token-file C:/secure/lead.token receipt --id RECEIPT_ID --action complete --note "Đã đối chiếu kết quả"
```

Các lệnh khác: `review --job ID --artifact ID --decision approve|revise|reject --note ...`, `complete-job --id ID --note ...`, `retry-job --id ID --note ...`, `cases`, `case show --id ID`, `case verify --id ID --note ... --evidence ...`, `case reopen --id ID --note ...`. Đóng hồ sơ chỉ cho trạng thái awaiting_verification và người có trách nhiệm với evidence; không coi lệnh này là một lượt CI tự chạy.

## Pilot Gmail

Cả 7 DW chỉ gửi tới người được phân công và đã được GitHub xác nhận là collaborator của repo dự án, kể cả người có quyền thông qua team. Thiếu repo, mapping username hoặc không xác minh được quyền giữ `waiting_membership` và tự thử sau 60 giây. Admin chỉ cần khai báo GitHub username/email một lần cho mỗi tài khoản; sửa mapping có hiệu lực cho lượt gửi tiếp theo. Xem chi tiết quyền GitHub API và quy tắc người nhận tại [Gmail MCP](GMAIL-MCP.md).

Kênh Gmail MCP được cấu hình bằng `DW_MAIL_MODE=gmail_mcp`, `DW_MAIL_FROM`, `DW_GMAIL_MCP_TOKEN_FILE` và `DW_GMAIL_MCP_LEDGER_DIR`. Admin cấp OAuth một lần qua CLI, sau đó worker tự refresh và gửi nền. Xem [hướng dẫn Gmail MCP](GMAIL-MCP.md). Không cần connector Gmail của Codex hoặc mở UI. Mode `gmail` cũ vẫn là SMTP riêng; không phải MCP và không tự fallback từ MCP.

Để kiểm chứng không gửi ra ngoài, dùng `DW_MAIL_MODE=spool`, một sender thử nghiệm và `DW_MAIL_SPOOL_DIR` trên máy. File `.eml` có cùng Message-ID được đối soát idempotent; không ghi nhận sent/accepted. Mặc định disabled nên chưa có tài khoản Gmail vẫn chạy được và giữ thông báo chờ.

```powershell
.venv\Scripts\python.exe -m app.worker_cli --actor admin mail status
.venv\Scripts\python.exe -m app.worker_cli --actor admin mail retry --id MAIL_ID --note "Đã sửa cấu hình"
```

Với uncertain, chỉ thêm `--confirmed-not-sent` sau khi đã đối soát nhà cung cấp rằng mail chưa gửi. Ghi chú và người cho phép retry được lưu audit. Mail được Gmail nhận chưa chứng minh người dùng đã đọc; không có receipt đọc mail trong pilot.

Các biến mail và token vận hành bị loại khỏi environment của Codex/Git/test subprocess. Địa chỉ và secret không đi vào prompt để chọn người nhận. Không dùng SMTP password thường của Gmail trong cấu hình; Outlook sẽ có adapter xác thực phù hợp ở đợt sau, giữ nguyên hồ sơ và mail outbox.
