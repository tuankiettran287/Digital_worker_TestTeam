# Kiểm chứng A01 triển khai code, test và PR — 23/11/2026

## Kết quả thực hiện

A01 nhận test được duyệt hoặc nhiệm vụ bảo trì có bằng chứng, lấy đúng repo được PM gán vào checkout riêng, tự chọn file cần đọc, sửa script trong phạm vi được cấu hình, chạy commands thực và sửa theo log. Khi kiểm tra đạt, worker commit/push nhánh `codex/dw-a01/<job_id>` và mở PR sẵn sàng review. Khi vẫn lỗi sau giới hạn sửa, worker mở draft PR với bằng chứng thật và bàn giao A02. Người nhận nội bộ có thể yêu cầu sửa; worker tiếp tục cùng job/branch/PR và công bố kết quả mới, không tạo PR thứ hai.

## Kiểm thử tự động

- Full suite: `.venv/Scripts/python.exe -m pytest tests -q --tb=short --basetemp .pytest_cache/a01-release-all` đạt **309 passed, 54 subtests passed**, một test symlink bỏ qua do quyền Windows và một cảnh báo Starlette/httpx deprecation.
- Sau cập nhật nhỏ về chức danh A01 và phân giải executable tương đối, các kiểm tra liên quan đạt **61 passed + 12 subtests** và **3 passed**. Kiểm tra executable tương đối dùng thư mục chạy của dự án; không phân giải theo thư mục host.
- `tests/test_automation_execution.py` kiểm tra file thật, pytest thật, sửa lỗi, draft/ready PR, feedback→cùng PR, retry sau commit, pending patch, missing input và PR request intent giữ nguyên qua lost response. Có kiểm tra từ chối commit ngoài patch do test process tự tạo và nguồn testcase bị supersede trước push.
- `tests/test_repository.py` dùng Git native và facade GitHub để kiểm tra owned checkout, clone intent, hồi phục sau clone/checkout/marker write, literal staging, fast-forward, divergence, lost push/PR/revision comment/ready response. Adapter riêng đạt **68 passed, 1 skipped**.
- `tests/test_a01_codegen.py` kiểm tra snapshot/hash thật, read requests, file mới qua restart, ranh giới đường dẫn/junction, giới hạn, skip/assertion guards và CodeContext.validate không ghi file.
- Review độc lập đã xác minh các sửa lỗi về stale approval, commit ngoài phạm vi, frozen PR intent, revision cache, clone recovery và hai nhánh retry. Các reproduction tương ứng đều có test hoặc adapter test.
- `compileall app scripts` và `node --check web/app.js` thành công.

## Smoke Codex CLI và test thực

`data/qa/a01-code-1170faa09e/result.json` ghi nhận:

- `real_codex=true`, `real_local_git=true`, `real_test_process=true`, `real_github_writes=false`.
- Nguồn đọc gồm `README.md`, `cart.py`, `tests/conftest.py`, `tests/test_existing.py` từ Git checkout thật.
- A01 tạo `tests/test_cart_discount.py`, chạy pytest thực với **3 passed**, mã thoát 0, rồi commit thật.
- Facade ghi nhận một push, một PR và một bàn giao; job completed, phase published. Checkout nguồn không đổi.
- PR URL `synthetic/pilot/pull/1` là giá trị giả lập, không phải PR tồn tại trên GitHub.

## Giao diện và tài liệu

Đã chạy giao diện FastAPI trên bản sao dữ liệu smoke ở desktop 1440×1000 và mobile 390×844. Kiểm tra hiển thị phase/branch/commit, test exit code, URL PR và log. `GET .../automation/logs/...` trả 200 với log pytest thật. Lưu cấu hình tương đương giữ project version 1; gửi yêu cầu sửa script trả 200, cùng job chuyển queued, receipt cũ chuyển returned. Không có lỗi JavaScript hoặc tràn ngang. Ảnh tại `data/qa/a01-*.png`. Service UI kiểm chứng riêng đã dừng.

DOCX v0.3 có 5 trang native editable, 12 yêu cầu FR-A01-EX, JSON được policy xác nhận và tham chiếu test có thật. Đã render bằng Word/Poppler, xem toàn bộ trang. QA tại `docs/document-build/a01-v03/document-qa.json`.

## Giới hạn đã ghi nhận

Chưa có repo dự án thật được PM gán, do đó chưa xác minh clone/push/mở PR qua GitHub live. Các facade không thực hiện ghi ngoài máy. Framework bất kỳ dùng argv được PM cấu hình; nhận diện tự động hiện hỗ trợ Playwright/Pytest. Test chạy trong checkout riêng và theo môi trường dự án, không phải một container OS được tạo tự động. Worker không merge PR hoặc force push. Review được tiếp nhận từ bàn giao nội bộ; tự theo dõi review comment trực tiếp từ GitHub PR là phần tích hợp tiếp theo.
