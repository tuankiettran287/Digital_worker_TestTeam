# SRS v0.7 — Đội ngũ Testing với GitHub chỉ đọc

Ngày: 27/11/2026. Đây là hợp đồng hiện hành cho luồng mặc định, theo yêu cầu chỉ thực hiện Testing và xuất file báo cáo. Thay thế các phần mặc định công bố issue/comment/PR trong v0.6 và SRS adapter trước đó.

## Mục tiêu và phạm vi

PM đưa bảy DW vào một hoặc nhiều dự án. Đội ngũ tự đọc nguồn công việc, xử lý, tự kiểm tra, phối hợp và bàn giao trong workspace. GitHub cung cấp issue, code và CI evidence; backend chỉ cần quyền đọc tương ứng. Không tự fork, push, tạo/sửa PR, issue, comment hoặc assignee trong chế độ này. Demo dùng UI và tắt mail.

## Phân công và trách nhiệm

Mỗi bổ nhiệm có Business Owner, Work Assigner, Validator, Backup Validator và Technical Owner. Skill chuyên môn tách khỏi quyền của dự án. Bổ nhiệm một DW vào dự án A không cấp quyền dữ liệu của B. Một runtime hiện thực thi các lượt AI tuần tự.

| DW | Trách nhiệm và bàn giao |
| --- | --- |
| M01 | Test plan, strategy, coverage và risk; chuyển L01/người review theo phân công. |
| L01 | Intake, triage, review và quyết định chuyên môn; phản hồi T01 hoặc chuyển bước đủ điều kiện. |
| T01 | Thiết kế/sửa test case và data; chuyển L01 review, giữ nguồn yêu cầu. |
| T02 | Chuẩn hóa bug local, chỉ rõ dữ kiện còn thiếu; chuyển L01/DW hoặc người nội bộ. |
| A01 | Đọc code/framework, sửa script local, chạy test và lưu evidence/patch; không công bố GitHub. |
| A02 | Phân loại fail bằng evidence, chuyển A01/T02 hoặc người xử lý hạ tầng/unknown. |
| P01 | Báo cáo status/cam kết, theo dõi blocker và deadline theo hồ sơ thực tế. |

## Yêu cầu chức năng

| Mã | Yêu cầu |
| --- | --- |
| SRC-01 | UI/API/CLI nhận `owner/repo`, HTTPS GitHub hoặc SSH clone URL hợp lệ và lưu canonical `owner/repo`; adapter vẫn kiểm tra định dạng nghiêm ngặt. |
| SRC-02 | Repo có thể để trống khi chuẩn bị; lưu link không phụ thuộc quyền ghi. Repo riêng tư cần backend GitHub CLI có quyền đọc; lỗi đọc được ghi rõ. |
| AUTO-01 | Khi có repo và auto_sync, tự khảo sát checkout riêng, đọc manifest/config/mẫu test có giới hạn và dùng Codex CLI phân tích framework/ngôn ngữ/vị trí test. Không yêu cầu nhập framework_notes trên UI. |
| AUTO-02 | Lưu kết quả theo binding repo/nhánh/workdir và commit, chia sẻ cho DW và phòng họp. Đổi binding xóa cache; scan cũ không được ghi vào binding mới. Ghi chú legacy giữ khi sửa cấu hình. |
| AUTO-03 | Scan chạy nền độc lập với intake issue/CI, dùng lock AI chung với job để giữ tuần tự; có cancellation và backoff lỗi. Scan không chạy setup/test, ghi GitHub hay tạo business job. |
| AUTO-04 | A01 nhận diện lại checkout công việc; controller chọn argv từ catalog có evidence và tôn trọng commands/scope đã cấu hình. Nhiều suite hoặc framework chưa rõ được chỉ ra thay vì chạy nhầm. Không coi dependency Selenium riêng lẻ là bằng chứng JUnit. |
| MODE-01 | Mặc định `read_only` cho dự án mới và schema cũ chưa có chế độ; `read_write` chỉ khi cấu hình tường minh. Đổi mode làm mất hiệu lực công việc mở thuộc cấu hình cũ. |
| MODE-02 | Guard ghi GitHub áp dụng trong runtime, retry, resume và đường CI/review; không chỉ ẩn nút trên UI. Intent đã thử ghi trước đó chờ đối soát, không giả thành công remote. |
| TEAM-01 | Runtime theo dõi nguồn/hàng đợi bền vững khi đóng UI, chống trùng và ràng buộc source snapshot, project version và bổ nhiệm. |
| TEAM-02 | Trong read_only, issue mở có sẵn được xét intake theo luật định tuyến và bổ nhiệm. Actions theo dõi run/attempt đủ điều kiện từ mốc gán repo; không tự rerun. |
| TEAM-03 | Handoff giữ nguồn, artifact, người/DW nhận và trạng thái. Tuyến GitHub cũ chuyển về người phụ trách nội bộ; không sửa assignee. |
| APPROVAL-01 | Owner/Assigner hiện hành có thể xác nhận test case nội bộ khi bổ sung việc. Controller ghi actor, thời điểm, source key/fingerprint; thu hồi duyệt phải xóa provenance. Không bắt sửa nhãn GitHub. |
| A01-01 | Chỉ thực thi trên repo được gán và framework nhận diện từ checkout hoặc cấu hình lệnh của dự án, có test case đủ điều kiện; dùng checkout riêng, phạm vi file đã cấu hình, timeout và giới hạn sửa hiện có. |
| A01-02 | Ghi local commit/patch, changed files, lệnh và exit code/check tails cùng test_status. Kết quả local có `phase=local_completed`, `publication=local`, không có PR mới. |
| LOOP-01 | A01 fail/timeout → A02 phân tích → phản hồi đúng A01 job/checkpoint local nếu automation_issue đủ căn cứ. Tối đa hai lượt A02 và tám bước handoff; mỗi A01 execution chịu max_fix_rounds riêng. |
| LOOP-02 | Product bug → T02/L01; hạ tầng, unknown, thiếu dữ kiện, nguồn cũ hoặc hết lượt → người phụ trách. Không suy diễn flaky hoặc tự xác nhận kết quả cuối. |
| REPORT-01 | Tự lưu report MD/HTML/ZIP theo project/job/artifact version; projection cập nhật sau xử lý và khi trạng thái review/case đổi. |
| REPORT-02 | UI tải từng phiên bản từ chi tiết job và ZIP tổng hợp từ dự án. Công việc chưa có kết quả không có link giả; lỗi lưu/tải có trạng thái để thử lại. |
| REPORT-03 | Báo cáo phân biệt draft/completed, pass/fail/not_run, review, artifact hiện hành và case verified. Xuất file không duyệt hay hoàn tất công việc. |
| REPORT-04 | Khi xử lý lỗi trước khi tạo artifact, báo cáo hiện trạng vẫn giữ bằng chứng automation đã ghi nhận, không nói chưa chạy nếu đã có checks. |

## File và API

File nằm ở `<data-dir>/reports/<project-id>/<job-id>/vN/`, gồm `report.md`, `report.html`, `report.zip` và `manifest.json`. ZIP chứa báo cáo và snapshot kết quả giới hạn; không xuất nguyên checkout, input/context, biến môi trường hoặc credential. Manifest chỉ ghi fingerprint mới sau khi toàn bộ file đã được lưu thành công.

| API GET | Kết quả |
| --- | --- |
| `/api/jobs/{id}/reports` | Danh sách phiên bản, trạng thái và download links. |
| `/api/jobs/{id}/reports/{md\|html\|zip}?version=N` | Tải phiên bản cụ thể. |
| `/api/jobs/{id}/export` | Alias MD tương thích, cố định phiên bản artifact được chọn. |
| `/api/projects/{id}/reports` | Danh sách report dự án, lỗi và link ZIP khi có kết quả. |
| `/api/projects/{id}/reports.zip` | ZIP tổng hợp các báo cáo được phép đọc. |

## Bảo mật và chất lượng

Mọi list/download kiểm tra phiên đăng nhập và scope dự án. Report không nằm trong static public; ID và đường dẫn được kiểm tra containment tại đúng project/job/version, chặn symlink và Windows junction. HTML escape dữ liệu không tin cậy. Nội dung xuất được giới hạn trường và che credential. Nguồn, commands, role, approval, ngân sách vòng lặp và cơ chế dừng giữ hiệu lực trong read_only.

`job.completed` nghĩa một phần việc đã bàn giao, không đồng nghĩa sản phẩm đạt. `test_status=passed` chỉ phản ánh commands đã chạy. `case.verified` cần người có trách nhiệm xác minh với evidence. Cuộc họp chat là trao đổi chuyên môn; chỉ action đã xác nhận mới đi vào queue nghiệp vụ và không tự cấp approval cho A01.

## Tiêu chí nghiệm thu và giới hạn

Nhận full URL như người dùng nhập; tạo dự án không đòi quyền push. Poison writers xác nhận không đi vào GitHub mutation; Git/pytest thật kiểm tra local pass/fail và vòng A02. Reports chịu kiểm tra auth/scope, escape, path/junction, interruption và trạng thái lỗi. Browser tải MD/HTML/ZIP và bộ report dự án trên dữ liệu QA tách biệt.

Xem [bằng chứng kiểm chứng](verification/2026-11-27-read-only-testing.md). Chưa nghiệm thu với repo/framework dự án thật vì PM chưa gán. Pilot không bao gồm tự merge, parallel AI, âm thanh họp hoặc email thật. Adapter read_write/Gmail cũ được giữ để tương thích, không được hiểu là bật trong demo hiện hành.
