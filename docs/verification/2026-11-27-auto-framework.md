# Kiểm chứng tự nhận diện framework — 27/11/2026

## Thay đổi

Form tạo/sửa dự án không còn ô ghi chú framework. Runtime tự khảo sát repo khi có GitHub binding và auto_sync, không cần chờ bổ nhiệm DW. Checkout riêng được đọc theo giới hạn; Codex CLI phân tích metadata/test sample và lưu framework, ngôn ngữ, vị trí, commit và evidence. Profile lưu qua restart, đổi repo/nhánh/workdir loại cache cũ. Các DW nhận bối cảnh tự động, gồm cả phòng họp và tuyến bàn giao test case đã duyệt.

Khảo sát chạy trên thread nền sau intake/reconcile, chia sẻ lock AI với các job. Clone/AI chậm không chặn tiếp nhận issue/CI của các dự án khác. Shutdown báo cancellation và chờ thread trong giới hạn. Bước khảo sát không chạy setup/test hoặc GitHub mutation, không tạo business job. Lỗi có trạng thái và backoff.

A01 nhận diện lại checkout công việc và chọn argv từ catalog; commands đã cấu hình vẫn ưu tiên. Framework/candidate không rõ hoặc nhiều suite thì nêu điều cần xác nhận, không chọn nhầm. Phạm vi file được sửa giữ theo cấu hình dự án.

## Test và review

24 framework tests đạt, bao gồm manifest có evidence, phân biệt app dependency, monorepo, workdir tương đương, plan tự động, commands override, cache/restart/rebind, backoff, handoff không có ghi chú, meeting context, survey chậm không chặn intake và khóa AI tuần tự. Một regression chạy unittest thật qua subprocess để chứng minh cả thư mục integration và unit được thu thập. Hai test roots độc lập không bị gộp thành plan chỉ chạy một phần. Manifest được ưu tiên trước mẫu test để repo có nhiều test backend không che khuất frontend framework.

Nhóm cuối frameworks/autonomy/meetings/runtime/employees/connectors đạt **94 tests và 14 subtests** trên mã ổn định sau các sửa cuối, gồm toàn bộ 24 framework tests. Frontend reports/meetings: **12 tests đạt**. `compileall` và `node --check` đạt.

Review độc lập tìm ra và đã xử lý các đường bỏ sót legacy notes trong handoff/meeting, survey chặn intake, workdir aliases, nhận nhầm Selenium thành JUnit và bỏ sót thư mục unittest. Các lỗi có regression RED→GREEN; review cuối không còn finding cần sửa. Bộ regression toàn repo đạt **907 passed, 1 skipped, 56 subtests**, 691.11 giây; lượt này bắt đầu trước các sửa review cuối, nên nhóm 94 tests phía trên được chạy lại sau cùng để kiểm chứng mã mới. Skip là kiểm tra symlink Windows cần quyền hệ điều hành, không phải lỗi framework discovery.

## Codex CLI và native Git thật

```powershell
.\dw.ps1 -m scripts.smoke_framework_discovery --directory ABSOLUTE_NEW_WRITABLE_DIRECTORY
.\dw.ps1 -m scripts.smoke_read_only --auto-framework --directory ABSOLUTE_ANOTHER_NEW_WRITABLE_DIRECTORY
```

Lượt khảo sát tại `data/qa-framework27-verified`: Codex CLI thật và Git clone local thật, nhận diện **Vitest + TypeScript + frontend**, evidence nêu `frontend/package.json` và `frontend/tests/cart.test.ts`. Không nhập ghi chú framework. Không chạy test trong bước khảo sát, không GitHub mutation và không tạo job nghiệp vụ.

Lượt thực thi tại `data/qa-framework27-auto-execution`: framework_notes và test_commands để trống. A01 tự chọn pytest từ repo, tạo venv, cài dependency, dùng Codex CLI thật viết automation, chạy pytest thật đạt và tạo MD/HTML/ZIP. Hai bước setup và bước test đều exit code 0. Kết quả `automatic_framework=true`, `framework_notes_empty=true`, `publication=local`, `test_status=passed`, `github_mutations=0`, `email_sent=false`.

Transport GitHub ở hai smoke là facade local có guard mutation. Đây là fixture QA, không phải repo dự án khách hàng. Lượt đầu khảo sát đã tạo đúng kết quả nhưng CLI print gặp encoding Windows; đã sửa JSON stdout và chạy lại entry point thành công ở thư mục verified.

## Browser QA

Server `127.0.0.1:18775` dùng DB QA riêng, background tắt. Browser xác nhận tạo dự án bằng full URL với framework_notes rỗng, không còn input framework; lưu form thành công. Sửa dự án cũng không có input và giữ nguyên ghi chú legacy đã tồn tại. Màn hình dự án hiển thị đúng profile Codex thực tế, mở được căn cứ/kết luận. Không JavaScript page errors; viewport 390px không tràn ngang. Screenshot 1440px và 390px đã xem trực quan.

Demo chính vẫn cổng 8765, mail off; fresh browser login đạt và form chính đã bỏ input framework. Không tạo project/issue QA trong dữ liệu người dùng, không đổi credential hoặc cấu hình tunnel. QA browser/server được đóng sau kiểm tra; demo chính giữ chạy.

Evidence local: `C:/Users/DELL/.codex/visualizations/2026/11/23/01a20760-6bd0-7893-869c-080427ee9ba9/` có `fw27-full.log/xml`, `fw27-final-stable.log`, `fw27-desktop.png`, `fw27-mobile.png`; hai thư mục `data/qa-framework27-*` ở trên có result.json, SQLite và checkout riêng, được loại khỏi Git.

## Giới hạn hiện hành

Khảo sát onboarding cache theo binding, có commit tham chiếu; không khẳng định tự cập nhật profile theo mọi commit mới trong cùng binding. A01 kiểm tra lại checkout khi thực hiện mỗi công việc. Chỉ đọc tối đa 10.000 tên file, 80 file metadata/mẫu và khoảng 400KB text; lockfile chỉ ghi nhận hiện diện. Tự chọn commands giới hạn ở catalog và môi trường hỗ trợ; pnpm/yarn hoặc lệnh riêng có thể cần argv nâng cao. Repo chưa có framework chỉ có kết luận/đề xuất, không giả test pass. Quyền đọc repo private vẫn cần tài khoản GitHub CLI phù hợp. AI tiếp tục chạy tuần tự.
