# Sửa đăng nhập qua Dev Tunnel — 27/11/2026

## Nguyên nhân quan sát được

UI qua tunnel tải được, nhưng POST `/api/login` trả403 trước xác thực. Header diagnostic tạm thời ghi nhận: Origin là `http://localhost:8765`, URL backend sau proxy là `https://localhost:8765`, forwarded host là hostname public trong ảnh và forwarded proto là `https`. Kiểm tra so sánh hai origin vì thế từ chối người dùng. Diagnostic không ghi password/cookie và đã gỡ khỏi source.

Đã xác minh qua tunnel thật rằng origin từ website khác được giữ nguyên, không bị rewrite thành localhost; các request đó trả403.

## Thay đổi

- `app/origin_policy.py` đọc `DW_PUBLIC_ORIGIN`: đúng một origin, không wildcard/userinfo/path/query/fragment hoặc port0. Thêm literal hostname vào TrustedHost.
- Giữ same-origin checks và xác thực hiện có. Chỉ chấp nhận trường hợp rewrite khi public origin đã cấu hình HTTPS, target là HTTPS localhost/127.0.0.1, Origin khớp HTTP authority/port nội bộ, forwarded proto đúng HTTPS và forwarded host khớp origin public.
- Cookie session có Secure khi request HTTPS. Frontend403 hiện thông báo nguồn bị chặn, thay vì chỉ báo không thể kết nối.
- `.env` local cấu hình đúng hostname người dùng đưa; không ghi hostname thật vào code hoặc thay đổi quyền chia sẻ tunnel. Mật khẩu và dữ liệu giữ nguyên, demo mail vẫn tắt.
- Launcher giữ kết nối65 giây. Tái hiện trước: health200 rồi dùng lại connection sau6giây bị timeout; sau điều chỉnh: cả baseline và request sau6giây đều200. Sau restart có một request đi qua connection cũ timeout; các kiểm tra mới và browser sau đó đạt. Stop nền chấp nhận cả commandline cũ và mới, vẫn kiểm tra đúng process/port/thời gian.

## Kiểm chứng

113 test backend đạt, 53.66 giây, exit0: proxy24case, API/password, paths, meetings, assignments và dashboard. Log/JUnit `po27final.log`, `po27final.xml` tại `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9`.

TDD: trước triển khai9test fail/8guard hiện có pass; reviewer tìm thấy port0 và dấu?/rỗng# bị chấp nhận, thêm7regression quan sát cả7fail rồi sửa. Reviewer kiểm tra lại và không còn finding. Test lỗi origin không gửi mail/GitHub và không đổi credential thực.

HTTP/browser thật trên chính tunnel trong ảnh, không mock API:

- Đăng nhập bằng credential local đã có:200, `/api/me`:200, cookie Secure.
- Chromium bình thường: đăng xuất → đăng nhập mới200 → vào workspace → mở Cuộc họp thành công.
- POST logout có origin ngoại lai với cookie hợp lệ:403; `/api/me` vẫn200.
- Reload cùng cookie vẫn vào workspace, không cần đăng nhập lại.
- Local `/api/health` và tunnel health đều200; service nền vẫn chạy, mail tắt.

Ảnh `devtunnel-login-fixed.png` trong thư mục evidence trên là browser qua tunnel thật. Không lưu cookie hoặc mật khẩu vào evidence. Những timeout trong quá trình điều tra được phân biệt với lỗi403; probe idle và chuỗi browser cuối đã đạt sau điều chỉnh keep-alive.

Tham khảo: [Microsoft Dev Tunnels security](https://learn.microsoft.com/en-us/azure/developer/dev-tunnels/security), [Microsoft Dev Tunnels về Host/Origin rewriting](https://pkg.go.dev/github.com/microsoft/dev-tunnels/go/tunnels). Bằng chứng cho bug cụ thể là request/header và các thử nghiệm runtime phía trên.
