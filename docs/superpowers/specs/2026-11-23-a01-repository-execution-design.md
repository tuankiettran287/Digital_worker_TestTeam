# A01 đọc repo, triển khai, chạy kiểm tra và mở PR

Người dùng đã giao A01 tự đọc repo PM gán, viết/sửa script theo framework dự án, chạy test và tạo PR. Đây là phần mở rộng được thực thi ngay trên runtime nhân viên số hiện có; giữ cơ chế tự nhận việc và bàn giao sáu DW.

## Luồng thực hiện

1. Nhận test đã duyệt hoặc bằng chứng bảo trì có provenance. Kiểm tra bổ nhiệm, repo và quyền thực thi của dự án.
2. Lấy repo được PM gán vào checkout riêng của từng job; dùng nhánh `codex/dw-a01/<job_id>`, lưu base commit và repo. Không dùng checkout làm việc của người dùng.
3. A01 xem cây file được Git theo dõi, nhận các file framework/test liên quan và tự yêu cầu đọc thêm file. Codex CLI trả thay đổi file có hash nguồn. Controller kiểm tra đường dẫn/phạm vi và ghi file vào checkout. Model không chọn lệnh chạy hoặc đích GitHub.
4. Controller chạy setup/check commands của dự án bằng argv, cwd đã kiểm tra, timeout/cancel và log có giới hạn. Có nhận diện Playwright/Pytest khi PM chưa đặt commands. Kết quả chạy thật được đưa cho A01 sửa tiếp, tối đa 2 vòng sửa mặc định.
5. Chỉ stage những file script đã được kiểm tra. Kiểm tra diff, commit, push nhánh và tạo PR trên đúng repo/base. PR sẵn sàng review nếu checks đạt; khi vẫn fail/timeout sau giới hạn sửa, tạo draft PR kèm kết quả thực và bàn giao. Không merge.
6. Lưu PR, commit, commands, mã thoát, log và trạng thái trong hồ sơ việc; bàn giao reviewer. Nếu lỗi test cần phân tích thì chuyển A02 cùng kết quả thật và liên kết PR. Thiếu cấu hình/bằng chứng bắt buộc là needs_input, không giả báo đã chạy hoặc đạt.

## Cấu hình theo dự án

Thêm `automation` JSON với `enabled=true`, `base_branch=''` (default branch của repo), `workdir='.'`, `allowed_paths=['tests/**','test/**','e2e/**','automation/**','src/test/**']`, `setup_commands=[]`, `test_commands=[]`, `timeout_seconds=600`, `max_fix_rounds=2`. Commands là mảng argv, không phải chuỗi shell. PM có thể cấu hình framework bất kỳ bằng commands và phạm vi file. Không lấy lệnh tác nghiệp từ nội dung issue hoặc kết quả mô hình.

Dữ liệu mẫu tiếp tục chỉ tạo draft local. Đầu việc thật cần repo được gán. Có thể tắt `automation.enabled` để giữ chế độ draft trong một dự án. Tắt theo dõi/pause/đổi repo hay phân công phải chặn tiếp tục tác nghiệp và hủy tiến trình đang chạy theo claim.

## Tính đúng và khả năng tiếp tục

Sổ `automation_runs` giữ phase, checkout, branch/base, số vòng sửa, commands/checks, commit và PR. File được đọc qua snapshot có giới hạn, loại file bí mật/binary và không vượt checkout qua symlink/junction. Ghi chỉ trong allowed_paths và phải khớp hash trước sửa. Không chèn skip/only để che lỗi. Kết quả chạy ghi từ process controller, không nhận lời tự báo pass của AI.

Git/PR dùng operation ID ổn định. Push không force và đối chiếu remote SHA. Tạo PR tìm lại branch/marker trước khi POST, xác nhận sau gửi để xử lý lost response. Kiểm tra nguồn gốc GitHub hiện hành và quyền dự án trước push/tạo PR và trước hoàn tất; kết quả đã gửi vẫn giữ trong sổ nếu scope đổi giữa chừng. Recovery không chạy lại effect đã xác nhận và không tạo PR mới cho cùng operation. Receipt renewal phải nhận biết cả effect PR đang cần đối soát.

## Kiểm chứng

Unit/integration với repo Git fixture thật, test process thật (pass/fail/repair/timeout/cancel), GitHub transport giả lập cho clone/publication và PR lost-response. Smoke dùng Codex CLI thật viết file test vào repo local fixture rồi chạy test thật; GitHub vẫn giả lập vì chưa có repo dự án được PM gán. Kiểm tra UI config/progress/check logs/PR link và toàn bộ suite hiện có.
