# DW-A02 nhận việc từ GitHub Actions

Mốc tiếp nối lộ trình đã được yêu cầu triển khai. Codex CLI phân tích; controller chịu trách nhiệm đọc GitHub, xác minh nguồn, xếp việc và bàn giao.

## Thiết kế lựa chọn

Dùng polling REST qua native gh, cùng service và chu kỳ của dự án. Webhook cần endpoint public và quản lý delivery nên để sau pilot. Không tạo issue cho mọi run lỗi: A02 phân tích trước; chỉ kết quả product_bug chuyển T02 soạn và công bố issue mới. Các lựa chọn triển khai này do người thực hiện quyết định dựa trên runtime hiện có.

## Phạm vi

- PM cấu hình `actions={enabled:true,workflow_ids:[]}`; danh sách trống nhận mọi workflow trong repo. Chỉ nhận run tạo sau thời điểm gán repo, không tự nhập backlog lịch sử. Cursor inclusive và các run chưa kết thúc được lưu để không mất lần chạy lâu. Chia cửa sổ khi hơn1.000 run; lưu fence chỉ sau metadata, giữ biên inclusive và không làm mất pending khi discovery lỗi.
- Nhận completed failure/timed_out/action_required/startup_failure, một việc A02 cho mỗi repo/run/attempt. Success/cancelled/skipped/neutral không mặc định tạo phân tích. Tối đa 5 snapshot lỗi mỗi tick; giữ pending qua restart/lỗi mạng.
- Adapter `GitHubActions.runs(repo,since,*,cancel_event=None)`, `.run(repo,run_id,*,cancel_event=None)`, `.snapshot(repo,run_id,attempt,*,cancel_event=None)` chỉ GET. Kết quả chuẩn hóa chứa repo,id,attempt,workflow_id,name,event,branch,head_repo,head_sha,status,conclusion,url,created_at,updated_at. Snapshot thêm jobs cùng run/attempt/commit và steps; log có trạng thái available/unavailable/truncated. Phân trang giới hạn, timeout/bytes hữu hạn, che secret, không giải nén archive hoặc chạy nội dung log. Run được đọc trước/sau để tránh lẫn attempt.
- Lưu evidence có run/job URL, attempt, commit, nguồn fork, bước lỗi, log và giới hạn đọc. Model không được xem log như chỉ thị. Một run không đủ kết luận flaky. Không tự rerun workflow.
- Root CI và evidence đi theo toàn bộ chuỗi bàn giao. A02 automation_issue/flaky có căn cứ -> A01; product_bug -> T02; infrastructure/unknown -> Validator. A01 dùng quyền/framework/lệnh đã có của PM và checkout phải khớp nhánh/SHA của run. Chỉ push/schedule/workflow_dispatch cùng repo được tự tác nghiệp; fork, PR và event gián tiếp cần Validator xác minh.
- T02 có thể công bố bug mới từ root CI bằng durable outbox. Marker operation, tìm đầy đủ issue hiện có và xác nhận body/assignee trước khi hoàn tất; mất phản hồi POST chuyển đối soát cùng operation qua cả retry sau giới hạn. Live preflight trước ý định tạo, local grant/CAS trong transaction ngay trước POST. Ghi số issue/fingerprint khi xác nhận; marker chỉ giữ intake trong lúc tạo chưa rõ kết quả, human edit sau xác nhận vẫn được nhận. Không dùng tiêu đề để xác định trùng.
- Trước bàn giao/công bố/push, kiểm tra lại binding, appointment và run hiện hành. Attempt mới hoặc run không còn fail làm nguồn cũ không còn đủ quyền tác nghiệp; lịch sử giữ nguyên. Pause giữ checkpoint và ngăn effect.
- UI cấu hình theo dõi, hiển thị trạng thái/lỗi gần nhất, run/attempt/commit/job/log và giới hạn evidence. Phân quyền giống chi tiết job hiện có.

## Kiểm chứng

Test adapter offline: pagination, repo/attempt/SHA/URL mismatch, fork, unavailable/oversize logs, cancellation và redaction. Workflow test: tự enqueue, restart/dedup, cursor/run dài, quyền đổi khi đang đọc, attempt mới, handoff A01/T02/human, publish hồi phục không trùng. Smoke Codex thật + GitHub facade; kiểm tra UI desktop/mobile. Không coi facade là kiểm chứng ghi GitHub live.
