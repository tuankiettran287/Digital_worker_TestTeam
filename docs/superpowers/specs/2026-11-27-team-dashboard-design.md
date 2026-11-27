# Dashboard và vòng vận hành đội Testing

Yêu cầu: demo qua UI liquid glass, dùng issue GitHub thật; chưa cần demo email. Giữ Codex CLI và 7 nhân viên có danh tính, skill và bổ nhiệm. Không tạo backlog, số liệu, CI/PR hoặc trạng thái chạy giả. Repo demo chờ PM chỉ định; repo source hiện chưa có issue mở.

## Bố cục

Thay trang mặc định bằng dashboard: sidebar điều hướng; thanh dự án và trạng thái kết nối; bốn chỉ số từ hồ sơ thật; sơ đồ vòng phối hợp; danh sách hồ sơ đang mở; việc cần người dùng phản hồi và timeline. Đội ngũ 7 DW, Dự án, Phối hợp và Thông báo vẫn hoạt động; giữ dialog, validation và phân quyền hiện hành. Bổ sung thao tác xác minh/mở lại hồ sơ qua UI có kiểm tra trách nhiệm.

Visual theo yêu cầu bổ sung: Microsoft Fluent / Windows 11 là nền: Segoe UI, toolbar gọn, sidebar có chỉ báo selected, card và input nhất quán. Kết hợp nền lavender/cyan dịu, lớp kính sáng trong, viền sáng và bóng mềm; chữ ink tương phản cao, màu nhất quán theo DW. Sidebar thu gọn trên tablet, điều hướng ngang ở mobile; không tràn ngang ở 390/1024/1440px. Dùng CSS/SVG nội bộ, không tải asset ngoài, hỗ trợ reduced motion và keyboard. Không dùng logo Microsoft hoặc nhận là sản phẩm của Microsoft.

## Luồng đội

L01 điều phối một hồ sơ gốc có nguồn, người chịu trách nhiệm, bước tiếp theo và bằng chứng. Không bắt mọi issue đi qua cả 7 DW. Requirement → T01 → L01 review → A01; release/risk → M01 → L01; bug thô → T02 → L01; test/CI fail → A02. Review sửa test quay về T01 có giới hạn. A02 chỉ giao A01 khi có bằng chứng automation, T02 khi là product bug, hoặc người phụ trách khi hạ tầng/thiếu dữ kiện. Vòng sửa automation phải bảo toàn PR hiện hữu hoặc dừng rõ ràng cần người xử lý, không tạo PR mới để giả tiến triển. Kiểm tra failure loop hiện hành và sửa các điểm dừng sai trong khả năng bảo toàn các ràng buộc này.

Job bàn giao xong không đóng hồ sơ. PR mở không đồng nghĩa đã merge; CI pass không đồng nghĩa nghiệm thu. Chỉ xác minh hồ sơ khi không còn phần việc mở, với evidence và người được phân công xác nhận. P01 theo dõi toàn bộ cam kết; M01 xem coverage/risk để đề xuất công việc tiếp theo. Sơ đồ README phân biệt rõ luồng đã thực thi với giới hạn pilot, không vẽ tính năng tương lai thành đã hoạt động.

## Demo bằng dữ liệu thật

Entry point demo UI phải tắt outbound mail một cách quyết định, không chỉ đổi giao diện. Giữ mail transport cho vận hành sau. Chỉ đọc backlog GitHub và hoạt động theo cấu hình/quyền đã được cấp; không tạo issue demo hoặc tự merge. Dự án chưa có repo/issues có empty state và thao tác cấu hình phù hợp.

## Chọn cách triển khai

Mở rộng FastAPI + JavaScript/CSS hiện có giúp giữ quyền, job, handoff và hồ sơ. Không thay framework hoặc làm mock dashboard tách khỏi runtime. Tách dashboard read model và script UI riêng để không làm app.js hiện hữu phình thêm. API danh sách/timeline phải giới hạn dữ liệu và tôn trọng project scope.
