# Kiểm chứng phòng họp native bằng chat — 27/11/2026

## Phần được kiểm chứng

Phòng theo dự án, chọn DW active, chat con người, mở vòng tuần tự bằng Codex CLI, lưu ý kiến/evidence, biên bản nháp, quyết định và action được chủ trì xác nhận. Pilot chỉ có chat theo lựa chọn của người dùng.

25 test backend phòng họp đạt; 8 Node regression UI đạt. Reviewer độc lập không còn finding sau các sửa được kiểm tra lại. Kiểm tra syntax của cả 4 module JavaScript đạt, `pip check` không có lỗi, `git diff --check` không báo whitespace lỗi. Full regression được ghi ở cuối tài liệu.

## Codex CLI thật

Đã chạy hai lượt **A01 → T01** bằng Codex CLI dùng tài khoản local đã đăng nhập, trên DB kiểm chứng riêng. A01 nêu điều kiện repo/framework/test case; T01 nhận được ý kiến A01 trong context rồi bổ sung acceptance criteria, test data và truy vết yêu cầu. Cả hai nêu rõ dữ kiện còn thiếu, không khẳng định đã chạy test hay tạo PR.

Sau hai lượt: `awaiting_host`, 2 ý kiến, 0 artifact/review nghiệp vụ, 0 WorkCase, 0 gọi GitHub, 0 gửi mail. Đây là smoke kỹ thuật ghi rõ **QA ONLY**, không phải backlog/issue của dự án khách hàng.

Evidence/script tại `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/meeting-real-smoke-evidence.json` và `smoke_native_meetings.py`. Không đưa credential vào evidence.

## Browser và dữ liệu lưu thật

Playwright Chromium dùng API/SQLite cô lập, không route giả phản hồi DW. Đã kiểm tra:

- Directory → tạo phòng qua UI, chỉ có DW active trong dự án.
- Gửi chat → mở vòng → hiển thị queued; chủ trì kết thúc sẽ hủy lượt chưa chạy.
- Đọc 2 ý kiến Codex thật cùng evidence; chat/biên bản nháp còn sau reload và restart server.
- Lưu nháp không giao việc; xác nhận từng action và biên bản mới kết thúc phòng.
- Hai action có người nhận/deadline: một người và một A01. Job A01 sau đó dừng ở `needs_input` vì chưa có test case duyệt; không thực thi automation.
- Link từ action sang job và từ job trở lại cuộc họp nguồn.
- Hàng đợi nghiệp vụ không trộn các lượt phát biểu: trước sửa hiển thị 4 job gồm 3 lượt họp, sau sửa chỉ 1 action nghiệp vụ; metric và danh sách khớp.
- Dialog tạo phòng ở 1440/1024/390 px có nút lưu nằm trong đáy dialog. Phòng/directory không tràn ngang. Không có JavaScript page error.
- Demo thực tế chưa có dự án: cả 6 màn hình × 3 kích thước không tràn ngang; Cuộc họp hiện trống và không cho tạo trước khi có dự án.

Ảnh và JSON: `all-ui-after/meeting-final-1440.png`, `meeting-final-390.png`, `meeting-create-390.png`, `meeting-concluded-390.png`, `meeting-ui-qa.json` trong thư mục evidence trên. Ảnh có **QA ONLY** là kiểm chứng riêng; database `data/ui-demo` không được seed.

## Các tình huống đối kháng và sửa lỗi

- Dùng cờ `task_kind=meeting_turn` trong job thường không vượt guard A01; source meeting không có liên kết DB bị chặn.
- Đổi project, pause/bổ nhiệm lại DW, thu hồi scope của người mở vòng hoặc kết thúc phòng trong lúc chạy: loại ý kiến cũ và không xếp tiếp lượt mất quyền.
- Người mở vòng là Owner/Assigner khác chủ trì phải còn vai trò và scope khi xử lý; nếu chủ trì cũ mất scope, người có quyền mới vẫn mở vòng hợp lệ. Migration lưu `meeting_rounds.started_by`.
- Chủ trì bị hạ quyền còn được quản lý cuộc họp nếu còn scope, nhưng không được nhờ vai trò chủ trì để tạo job DW vượt quyền giao việc hiện tại.
- Bắt đầu đồng thời chỉ một request thành công; complete lặp chỉ một utterance và một job kế tiếp. Action hợp lệ rồi tới người nhận sai scope làm rollback cả lô và trạng thái kết thúc.
- Lỗi Codex từng đi vào `Store.fail` tạo ý định email và tăng bộ đếm nghiệp vụ. Sau sửa dùng fail riêng của cuộc họp; không có mail intent, business counter hay generic retry cho lượt phát biểu.
- UI kiểm tra session/room generation, chặn read cũ ghi đè mutation mới, xóa nội dung mất quyền và render model output bằng text an toàn. POST bị từ chối kiểm tra lại quyền đọc, không xóa nội dung vẫn được phép xem.
- Link nguồn từng mở phòng cũ sau khi người dùng đã sang Đội ngũ trong lúc chờ. Browser tái hiện RED: trang Team nhưng roomId cũ bị ghi; GREEN: vẫn Team và roomId null, không có callback cũ mở phòng.

## Giới hạn thực tế

Chưa có repo dự án thật được PM gán; smoke không xác nhận chất lượng ý kiến trên issue/CI/PR thật. Không tạo meeting giả trong demo chính, không gọi GitHub/mail trong smoke, không push hoặc merge. Action của con người được lưu với người nhận/deadline; đây chưa phải hệ thống lịch họp hay audio/video conference. Bối cảnh transcript đưa vào Codex có giới hạn, không phải truy cập toàn bộ repo.

## Regression toàn hệ thống

Full regression: **800 passed, 1 skipped, 56 subtests passed**, 590.47 giây, exit 0. Log/JUnit: `mt27f.log` và `mt27f.xml` tại thư mục evidence trên.

Sau hai regression bổ sung về thu hồi vai trò của người mở vòng, module backend cuối được chạy riêng: **25 passed**, 6.11 giây. UI cuối: **8 passed** qua Node test runner; các race về link nguồn được tái hiện/sửa bằng browser như mô tả trên. Hai test mới này không nằm trong snapshot collection của lượt full regression 800 test.

Demo chính đã restart với backend cuối tại `http://127.0.0.1:8765`; kiểm tra health `ui_demo=true`, `mail_enabled=false`, 0 dự án và 0 phòng họp. Hai server QA cùng browser kiểm chứng đã đóng; dữ liệu/evidence QA được giữ riêng.
