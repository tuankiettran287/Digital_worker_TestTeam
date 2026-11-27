# Kiểm chứng dashboard và vòng phối hợp — 27/11/2026

## Kết quả

Full regression: **728 passed, 1 skipped, 56 subtests passed**, 356.30 giây, exit code 0. Python dependency check không có lỗi; `node --check web/app.js` và `web/dashboard.js` đạt.

Log/JUnit: `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/u27f.log` và `u27f.xml`. Dùng basetemp ngắn `u27f` để tránh giới hạn đường dẫn Git trên Windows. UI evidence tại `ui-qa-2026-11-27.json` trong cùng thư mục.

## Backend và loop

Dashboard project scope, case reads, verify/reopen trách nhiệm và evidence, counters thật, loại sample và mail-off profile có kiểm thử. Có 7 test mới cho dashboard và 5 test mới cho loop. Các test được quan sát thất bại trước triển khai, rồi đạt cùng các nhóm regression liên quan.

Luồng A01 fail → A02 automation_issue → giao lại chính A01 → sửa cùng PR được kiểm tra bằng Git và pytest local, facade cho GitHub. Reviewer độc lập chạy 12 test mới và probe hai vòng fail liên tiếp: một A01 job, một PR, hai lần cập nhật PR, hai receipt phản hồi; hết lượt chuyển người phụ trách. Không gọi GitHub thật trong các kiểm thử này.

Reviewer không tìm thấy lỗi backend/launcher cần sửa. Gửi mail bị tắt trước khi background task khởi chạy; test cấu hình spool và tick notification vẫn không tạo `.eml`. Launcher được kiểm tra start/reuse/stop và parse PowerShell.

## Browser và thị giác

Playwright Chromium render ở 1440, 1024 và 390 px: không có tràn ngang hoặc JavaScript page error. Đã xem ảnh desktop, mobile và login; điều chỉnh cỡ chữ phụ, hướng header và lớp kính để nội dung mobile được vẽ ổn định. Backdrop blur dành cho shell/navigation/dialog; content panels dùng nền kính trong để giảm chi phí vẽ.

Đã kiểm tra bằng thao tác UI: mở hồ sơ nhân viên và tải link skill; 7 nhân viên; dự án trống và native validation; Phối hợp; Thông báo; Ctrl+K/tìm kiếm; bộ lọc; lỗi mạng giữ snapshot có nhãn rồi phục hồi; điều hướng tới vòng phối hợp. Reduced-motion được nhận đúng.

Thao tác case detail → verify (hai evidence) → reopen giữ lịch sử được kiểm tra bằng network fixture **chỉ trong context QA**, chặn cả POST. Không lưu dự án/issue/case giả vào database demo. Kết thúc QA gỡ route fixtures, reload dữ liệu thật và xác nhận project count vẫn 0.

Ba lỗi frontend được reviewer chỉ ra, tái hiện trước khi sửa và kiểm tra lại trên browser:

- Logout/reset để lại project/metric trong DOM: sau sửa xóa nội dung riêng, selector về tất cả và metric về dấu chờ; không dùng dữ liệu người trước khi đọc profile mới lỗi.
- Danh sách báo 9 nhưng chỉ render 8: sau sửa hiển thị đủ 9; danh sách toàn bộ tối đa 100 dòng API nằm trong vùng cuộn có keyboard access.
- Khi chưa xác định profile, nút nạp mẫu có thể hiện trong demo: sau sửa mặc định ẩn và chỉ hiện khi đã xác nhận profile thường.

Không còn finding hoặc minor được hoãn. Ba sơ đồ Mermaid trong README đã parse/render bằng Mermaid 11.12.1; SVG lưu tại docs/assets. Ảnh preview là workspace thực tế khi chưa có dự án, không phải mock dữ liệu.

## Runtime và phạm vi thực tế

Demo chạy tại `http://127.0.0.1:8765`, profile `ui_demo=true`, `mail_enabled=false`; Codex CLI và GitHub CLI có sẵn. Có sẵn CLI không chứng minh authentication/quyền/framework của một repo dự án chưa được chỉ định. Dữ liệu riêng tại `data/ui-demo`, vẫn đăng nhập và kiểm tra quyền.

Repo và issue thật sẽ do PM gán theo từng dự án. Chưa có repo dự án nên chưa chạy end-to-end trên issue/CI/PR thật trong đợt này. Không tự gán repo source, tạo issue demo, gửi mail hoặc merge PR. Dữ liệu vận hành cũ được giữ riêng; service demo không dùng database của worker headless.
