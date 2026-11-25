# Kiểm chứng A01 tự xử lý PR review — 24/11/2026

## Phạm vi đã triển khai

A01 tự theo dõi formal review GitHub trên PR của chính job đã được giao. Review tin cậy có trạng thái yêu cầu sửa được nhận vào queue của cùng job, tiếp tục trên cùng nhánh và PR, dùng test/checkpoints hiện có. Runtime lưu review/batch, gộp yêu cầu, chống trùng và kiểm tra quyền hiện hành trước tác nghiệp. Không tự merge.

## Bằng chứng kiểm thử

- Full suite `pytest tests -q --tb=short --basetemp .pytest_cache/pr-review-full1`: **417 passed, 54 subtests passed**, một test symlink bỏ qua do quyền Windows, một cảnh báo deprecation Starlette/httpx.
- Sau bổ sung chống thông báo trùng qua lỗi kết nối, kiểm tra approval đúng commit và khôi phục cổng duyệt khi review bị rút, suite tập trung `tests/test_pr_review_followup.py tests/test_github_reviews.py` đạt **110 passed** tại `.pytest_cache/pr-review-release-final`. Ba ca rút review/cổng duyệt cũng chạy lại thành công sau chỉnh nhãn disposition.
- Adapter GitHub riêng đạt **87 passed**: native GET pin github.com, giới hạn thời gian/bytes, toàn bộ trang reviews/comments, metadata repo/base/head trước/sau, URL/SHA/identity, duplicate và payload không hợp lệ.
- Kiểm thử workflow dùng Git checkout/commit và pytest thật với facade GitHub: nhiều reviewer, cùng reviewer gửi thêm khi đang chạy, review bị rút trước/sau nhận việc, bỏ một reviewer nhưng giữ yêu cầu còn lại, restart, pause/rebind, head đổi, policy grant thay đổi trong live lookup, và nguồn internal→GitHub nhiều lượt.
- Fingerprint dùng review ID, commit review và nội dung cùng anchor gốc; không dùng vị trí dòng hiện tại, timestamp comment hay association để tạo phiên bản công việc. Kiểm thử mô phỏng GitHub làm inline comment outdated không tạo lượt sửa thứ hai.
- Review chấp thuận chỉ được hiển thị là hiện hành khi khớp commit PR đang đọc. Approval/merged/closed có notification riêng, chống lặp qua polling, lỗi kết nối hoặc pause. Không suy diễn approval thành merge hoặc thỏa mọi branch protection.
- Review độc lập đã tái hiện và xác minh các sửa lỗi cho lịch sử token, quyền bị thu hồi trong live read, same-author followup, mutable anchor và notification.

## Smoke Codex CLI thật

Chạy `python -m scripts.smoke_a01 --review`. Bằng chứng tại `data/qa/a01-code-78f09b7467/result.json`:

- Codex CLI thật đọc source/fixture, viết script; Git checkout và commit thật.
- Lượt đầu pytest **3 passed**, tạo một PR qua facade.
- Review từ reviewer synthetic được monitor tự nhận; A01 thêm test cho hai sản phẩm, coupon và hai lần reload.
- Lượt sau pytest **4 passed**, commit mới, **vẫn một PR** và một comment xác nhận lượt sửa. Job completed, revision_round 1, review_watch updated, không còn yêu cầu chờ.
- Checkout nguồn không đổi. `real_github_writes=false`; PR URL synthetic là giá trị giả lập, không phải PR live.

## UI, policy và vận hành

Đã kiểm tra FastAPI/UI thật trên bản sao dữ liệu smoke ở 1440×1000 và 390×844. UI hiển thị reviewer, lần đọc, số yêu cầu chờ, review URL, event xử lý và hai lượt test. Link đúng repo/PR, text nguồn được hiển thị inert. Không có lỗi JavaScript hoặc tràn ngang.

Lưu danh sách `QA-lead / External-qa / qa-LEAD` chuẩn hóa thành `external-qa, qa-lead`; execution version giữ 1, review policy version tăng 2. Policy review thay đổi không tự vô hiệu hóa execution checkpoint, nhưng grant hiện hành được kiểm tra lại trước effect.

Skill A01 đã cập nhật và qua quick_validate. Python compileall và JavaScript syntax check thành công. Ảnh QA lưu dưới `data/qa/pr-review-*.png`.

Service chính đã khởi động lại với bản cập nhật tại `http://127.0.0.1:8765`; `/api/health` trả `status=ok`, Codex CLI và GitHub CLI khả dụng. Service QA riêng trên cổng 8766 đã dừng; kiểm tra listener chỉ còn cổng 8765.

## Giới hạn và mốc kế tiếp

Chưa có repo dự án thật được PM gán; transport GitHub và reviews trong smoke đều giả lập. Kiểm tra đọc–ghi GitHub là optimistic, không có transaction nguyên tử giữa dịch vụ và GitHub. Review bị rút sau khi đã soạn/commit có thể cần đối soát; giữ checkout/evidence, không reset hoặc force push. General PR comments và bot/outsider không mặc định kích hoạt sửa code.

Mốc kế tiếp là A02 lấy GitHub Actions run/job/log thất bại, phân loại bằng chứng thực và phối hợp với A01/T02. Webhook, live deployment và branch-protection integration thuộc các đợt sau pilot.
