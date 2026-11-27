# Tự nhận diện framework kiểm thử

Người dùng yêu cầu bỏ việc nhập ghi chú framework và để AI tự nhận diện repo. Tiếp tục luồng GitHub chỉ đọc và Testing local đã được chấp thuận.

Khi dự án có repo và bật tự theo dõi, runtime khảo sát checkout riêng ngay cả trước khi bổ nhiệm DW. Chỉ đọc manifest/config/test source có giới hạn; không chạy setup hay test trong bước khảo sát. Controller nhận diện các bộ test có evidence, Codex CLI phân tích snapshot và lưu kết luận cùng commit, vị trí và điểm chưa rõ. Các DW dùng kết quả này; UI chỉ hiển thị trạng thái/kết quả, bỏ trường ghi chú. Ghi chú cũ giữ để tương thích, không yêu cầu nhập lại.

A01 kiểm tra lại metadata ở checkout của chính công việc trước khi chọn plan: hỗ trợ các framework phổ biến dựa trên manifest/config thật, tôn trọng commands/workdir/phạm vi sửa đã cấu hình. Nhiều suite không rõ đích hoặc repo chưa có framework thì ghi cần xác nhận thay vì chọn bừa. AI không trực tiếp cấp quyền chạy lệnh tùy ý; commands từ controller và config dự án.

Quyết định triển khai: dùng GitRepository và CodeContext hiện có để giữ ownership, giới hạn đọc và cancellation. Cache khảo sát theo repo/nhánh/workdir, không tăng project version hoặc tạo business job. Khảo sát và thực hiện job dùng cùng lock AI để không làm thay đổi mô hình tuần tự. Đổi repo/cấu hình trong lúc khảo sát không được ghi kết quả cũ vào dự án mới. Lỗi đọc/AI có trạng thái và thời gian thử lại; không chặn tiếp nhận backlog.

Kiểm chứng: catalog có evidence và không nhầm app dependency thành test; ambiguous monorepo; local execution auto plan; cache/restart/rebind; cancellation; không chạy command/GitHub mutation khi khảo sát; UI bỏ input, lưu được form, hiển thị profile và không tràn trên mobile. QA tách khỏi database người dùng.
