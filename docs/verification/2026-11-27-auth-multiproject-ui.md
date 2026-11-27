# Kiểm chứng tài khoản, nhiều dự án và giao diện — 27/11/2026

## Backend

Regression trước phần phòng họp: **777 passed, 1 skipped, 56 subtests passed**, 391.45 giây, exit 0. Log/JUnit tại `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/am27f.log` và `am27f.xml`.

20 test mật khẩu kiểm tra migration, tên đăng nhập, hash/salt, nhập sai, giới hạn đăng nhập, bootstrap riêng tư, đổi mật khẩu và thu hồi phiên. 29 test phân công kiểm tra scope, vai trò, atomic rollback, idempotency và cô lập dự án. Một test đồng bộ cùng issue số 1 trong hai repo/framework khác nhau rồi xử lý queue bằng runner fixture: bối cảnh không trộn; pause/đổi A không đổi B. Không gọi GitHub thật.

Reviewer độc lập chạy 49 test tập trung và không tìm thấy lỗi backend còn mở. PBKDF2-HMAC-SHA256 dùng 600.000 vòng; file bootstrap có ACL riêng trước khi ghi. Token tích hợp vẫn tương thích; UI dùng username/password.

## UI thực tế

Playwright Chromium đăng nhập thật, chuyển trạng thái thật trên API/SQLite cô lập. Database demo của người dùng không được seed. Các fixture ghi rõ QA, auto-sync tắt, runtime nền tắt, outbound mail tắt. Không thực hiện automation trên repo fixture.

- Kiểm tra cả 5 màn hình ở 1440/1024/390 px khi trống và khi có dữ liệu; không tràn ngang, không page error.
- Login: hiện/ẩn mật khẩu, lỗi chung không lộ tài khoản, đăng nhập bằng bootstrap và xóa input mật khẩu sau thành công.
- Đổi mật khẩu trên UI; phiên hiện tại tiếp tục, cookie cũ bị thu hồi.
- Bổ nhiệm qua UI: danh sách người đủ quyền giao nhau theo dự án; lô 2 dự án × 2 DW tạo 1, giữ nguyên 3; gửi lại giữ nguyên cả 4 và không hủy job A01 đang chờ.
- Chuyển từng tab trong hồ sơ nhân viên, job và hồ sơ công việc; xác minh hồ sơ bằng kết quả/evidence được lưu thật trong fixture.
- Tiếp nhận và xác nhận hoàn tất bàn giao; đánh dấu thông báo đã đọc và lọc đã đọc.
- Tài khoản reviewer chỉ thấy một dự án được cấp; ẩn bổ nhiệm không có quyền. Logout xóa nội dung riêng khỏi DOM.

Đã xem ảnh desktop/mobile. Ảnh ở `all-ui-after` trong thư mục evidence trên; tên có `QA` là dữ liệu kiểm thử cô lập, `actual` là demo thực tế chưa có dự án. Phần phòng họp được kiểm chứng riêng sau khi tích hợp.

## Các lỗi đã tái hiện và sửa

- Reply 401 của request cookie cũ đến sau khi đổi mật khẩu từng đưa UI về login, dù cookie mới hợp lệ. Sau sửa, session generation bỏ reply cũ và giữ tài khoản mới.
- Danh sách dự án đọc chậm từng chọn ngược về A sau khi người dùng đã chọn B. Sau sửa, generation của danh sách và lựa chọn giữ đúng B.
- Mở A chậm từng đẩy tab Queue của B về Overview. Sau sửa, chọn tab trước request, không còn mutation sau await cũ.
- Footer dialog nằm ngoài đáy dialog trên desktop. Đo trước sửa: đáy nút 948 > đáy dialog 925; sau sửa 924 ≤ 925.

## Giới hạn

Các lượt AI vẫn tuần tự. Chưa có repo dự án thật được PM gán, nên chưa xác nhận E2E issue/CI/PR trên dự án thật. Không gửi mail, tự merge hoặc push bản local trong đợt kiểm chứng này. Full regression sau phần phòng họp được ghi ở tài liệu phòng họp.
