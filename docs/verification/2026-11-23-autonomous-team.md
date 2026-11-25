# Kiểm chứng đội ngũ DW chủ động — 23/11/2026

## Phạm vi đã thực hiện

Sáu DW tự nhận backlog GitHub theo chức trách; runtime gọi Codex CLI, kiểm tra đầu vào, công bố kết quả và ghi nhận bàn giao có người chịu trách nhiệm. T01 → L01 review → A01, A02 → T02/A01/người duyệt, M01 → L01 và các tuyến kết thúc tới người duyệt được kiểm chứng. Sáu SKILL.md thật được runtime nạp và lưu hash theo phiên bản artifact.

## Bằng chứng

- Toàn bộ suite `pytest tests -q --tb=short --basetemp .pytest_cache/team-release-203` đạt **203 passed, 12 subtests passed**. Có một cảnh báo deprecation của Starlette/httpx, không có test lỗi.
- `python -m compileall -q app scripts` và `node --check web/app.js` thành công.
- Các ca bổ sung trong `tests/test_teamwork.py` xác minh đổi bổ nhiệm người gửi/người nhận, đổi framework, confirmed recovery kiểm tra nguồn thật trước local finalize, cạnh tranh giữa hai snapshot, hoàn tất bug trùng không chạy lại AI, phân biệt human/peer approval, vòng sửa và giới hạn bàn giao.
- `tests/test_github_work.py` xác minh comment có operation marker, paging, lost response, thêm assignee và giữ nguyên source/comment cũ. `tests/test_live_source.py` kiểm tra đọc một issue, closed/PR và sai mã issue.
- Smoke dùng **Codex CLI thật** và **GitHub giả lập** tại `data/qa/team-codex-01a7d9f272/result.json`, hoàn tất đủ sáu vai trò. T01/L01 thực hiện hai vòng sửa rồi chuyển người phụ trách. A01 tự phát hiện một test case khác đã duyệt và bàn giao script draft. Luồng T01 → L01 approve → A01 được xác minh bằng integration test với runner xác định.
- Giao diện thật chạy FastAPI được kiểm tra ở 1440×1000 và 390×844. Đã thực hiện tiếp nhận/hoàn tất human receipt trong bản sao dữ liệu smoke, kiểm tra sáu route controls và kết quả chuyên môn trong chi tiết việc; không có lỗi JavaScript hoặc tràn ngang. Ảnh QA giữ tại `data/qa/team-*.png`.
- DOCX v0.2 có 7 trang, được xuất PDF bằng Word, render bằng Poppler và xem từng trang. Manifest hash, kiểm tra tên test và QA tại `docs/document-build/autonomous-team-v02/document-qa.json`.
- Service chính đã khởi động lại bằng mã mới và `/api/health` trả HTTP 200. Dự án mẫu đang bật theo dõi và phối hợp, chưa gắn repo. Service UI kiểm chứng riêng đã dừng.

## Giới hạn xác minh và vận hành

Chưa có repo dự án thật, nên chưa ghi hoặc assign GitHub thật. PM cần gán repo, framework và bổ nhiệm theo dự án. A01 hiện bàn giao script draft và hướng dẫn xác minh; chưa đọc checkout code, tạo PR, merge hoặc chạy test thật. Các lượt AI chạy tuần tự. Service cần được chạy lại sau khi khởi động lại Windows.

GitHub dùng kiểm tra nguồn trước và sau thao tác cùng sổ operation, chưa có transaction nguyên tử với GitHub. Nếu phân công thay đổi sau khi một effect đã gửi mà chưa đối soát xong, hệ thống giữ operation và tạo việc đối soát cho người phụ trách; không tự phát lại effect đó.
