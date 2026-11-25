# Digital Worker cho team Testing

Bản pilot gồm7 thành viên: DW-P01, DW-M01, DW-L01, DW-T01, DW-T02, DW-A01 và DW-A02. Service nền tự nhận việc từ GitHub/lịch, phối hợp và gửi email đúng người cần phản hồi. PM gán repo/framework/bổ nhiệm; admin nhập email theo tài khoản. Codex CLI là AI backend. Hồ sơ vấn đề gốc giữ trách nhiệm đến khi có ghi nhận xác minh; hoàn tất bàn giao của một DW chưa đóng hồ sơ.

## Vận hành hiện hành: không cần UI

Thông báo chỉ gửi cho người đang được phân công và là collaborator của repo GitHub thuộc dự án. Admin liên kết tài khoản qua `worker_cli set-github-login --user USER --login GITHUB_USER`, rồi nhập email qua `set-email`. Runtime xác minh quyền GitHub trước từng lần gửi; người ngoài repo hoặc chưa xác minh được giữ thư chờ, không gửi sang người khác.

```powershell
.\start-worker.ps1
.venv\Scripts\python.exe -m app.worker_cli --actor admin status
.\stop-worker.ps1
```

Worker không mở HTTP hay trình duyệt. Gmail MCP được gắn vào runtime qua `DW_MAIL_MODE=gmail_mcp`, dùng OAuth offline để gửi nền; xem [thiết lập Gmail MCP](docs/GMAIL-MCP.md). Khi chưa có sender/recipient hệ thống giữ mail chờ, không giả lập sent. Admin gắn email bằng `worker_cli set-email`, cấu hình dự án qua `configs/project.example.json`. Mail có nội dung, evidence, mã bàn giao/phiên bản và link GitHub/lệnh CLI; phản hồi trên GitHub hoặc CLI có xác thực. Chế độ `spool` chỉ ghi `.eml` local. Outlook là adapter ở đợt sau.

Xem [mô hình hoạt động7 DW](docs/OPERATING-MODEL-v0.5.md) và [hướng dẫn headless/Gmail](docs/HEADLESS-OPERATIONS.md). Các mục giao diện web bên dưới giữ cho bản tùy chọn và tương thích cũ; luồng vận hành mới dùng service/CLI/email.

## Mô hình nhân viên số

Bảy DW có hồ sơ nhân viên ổn định trong đội, độc lập với từng lần giao việc. Một nhân viên có thể được bổ nhiệm ở nhiều dự án. Mỗi phân công ghi quản lý, người giao việc, người duyệt và người vận hành riêng theo dự án.

Màn hình Đội ngũ hiển thị chức trách, phân công, việc đang làm, phần việc chờ đồng nghiệp và kết quả đã bàn giao. Hồ sơ nhân viên lưu kế hoạch ngày, lịch sử công việc, phản hồi người duyệt và kinh nghiệm từ đầu ra đã được con người duyệt. Khi nhận phần việc, runtime ghi kế hoạch và truyền hợp đồng làm việc, chức trách cùng kinh nghiệm đúng dự án vào Codex. Kinh nghiệm dự án khác được cô lập theo quyền. Đổi tên hoặc bổ nhiệm thêm dự án giữ nguyên danh tính và lịch sử nhân viên.

GitHub Issues là đầu vào phân công theo chức trách. Kết quả được ghi về hồ sơ công việc của nhân viên và chuyển tới đúng người nhận bàn giao. Chất lượng được đánh giá từ review thực tế và số phút người thực hiện, chỉ hiển thị số liệu đã có.

## Skill của từng DW

Hướng dẫn chuyên môn nằm trong7 file `SKILL.md` tại `.agents/skills/dw-p01`, `dw-m01`, `dw-l01`, `dw-t01`, `dw-t02`, `dw-a01`, `dw-a02`. Mỗi skill có frontmatter cho Codex, chức trách, cách nhận việc, cộng tác, tiêu chí chất lượng và quy tắc bàn giao. Hồ sơ nhân viên và phân công dự án được lưu độc lập với các skill này.

Runtime đọc nội dung skill khi xử lý, kiểm tra mã băm đã ghi trong bối cảnh công việc rồi truyền nội dung tới Codex CLI. Mỗi phiên bản đầu ra giữ bối cảnh nhân viên, người nhận bàn giao, kinh nghiệm được duyệt và mã băm skill đã dùng. Có thể tải skill trực tiếp từ hồ sơ nhân viên. Thay đổi skill trong lúc ca đang xử lý sẽ yêu cầu chạy lại với phiên bản mới.

## Chạy local trên Windows

Cần Python 3.11 trở lên, Node.js, Codex CLI và GitHub CLI. Đăng nhập bằng `codex login` và `gh auth login` trên tài khoản được phép dùng dữ liệu dự án.

```powershell
cd F:\Digital_worker
.\start.ps1
```

Mở [workbench local](http://127.0.0.1:8765). Đọc mã đăng nhập ban đầu từ `data/bootstrap-token.txt` và nhập vào màn hình đăng nhập. Thư mục `data` lưu SQLite, phiên đăng nhập và token local, được loại khỏi Git. Script chạy server trên loopback. Tắt bằng Ctrl+C, chạy lại cùng script để tiếp tục.

Có thể sao chép `.env.example` thành `.env` để đổi cổng, model, timeout hoặc thư mục dữ liệu. Các phiên DW dùng `codex exec` với cấu hình cá nhân được bỏ qua. Khi cần model cụ thể, đặt `DW_CODEX_MODEL` theo quyền của tài khoản.

Sau khi cài môi trường Python, chạy service nền để DW tiếp tục làm việc khi đóng trình duyệt. Nếu đang chạy `start.ps1` trên cùng cổng, dừng phiên đó bằng Ctrl+C trước.

```powershell
.\start-background.ps1
.\stop-background.ps1
```

Hai script hỗ trợ `-Port`. Tiến trình chỉ lắng nghe trên loopback. Nhật ký và bản ghi PID theo cổng nằm trong `data/background`. Script dừng xác minh tiến trình và cổng trước khi kết thúc service. Sau khi khởi động lại Windows, chạy lại script khởi động để tiếp tục theo dõi.

## PM đưa DW vào dự án

1. Tạo dự án. Repo dùng dạng `owner/repo`, có thể để trống trong giai đoạn chuẩn bị.
2. Ghi framework, ngôn ngữ, mẫu testcase và quy ước automation trong cấu hình dự án. Mở **DW-A01 triển khai và kiểm tra repo** để đặt nhánh gốc, thư mục chạy lệnh, phạm vi file, lệnh chuẩn bị/kiểm tra, timeout và số vòng sửa. Mặc định DW-A01 được phép triển khai trên repo được PM gán. Có thể tắt để chỉ soạn bản nháp. **Tự theo dõi và sửa theo GitHub PR review** bật mặc định; reviewer tin cậy bổ sung nhập mỗi dòng một username GitHub.
3. Bổ nhiệm từng DW với Business Owner, Work Assigner, Validator, Validator dự phòng và Technical Owner. Một người có thể kiêm nhiệm nếu có đủ vai trò.
4. Giữ **Tự theo dõi và làm việc** bật để DW nhận việc qua service nền. Dự án mới bật mặc định, chu kỳ kiểm tra mặc định 60 giây. Service chờ kho GitHub và bổ nhiệm đang hoạt động. PM có thể xem lần kiểm tra gần nhất, lỗi và tạm dừng theo dõi trong cấu hình.
5. Giữ **Đội ngũ tự phối hợp và bàn giao** bật để sáu DW tự chuyển phần việc tiếp theo. Trong **Tuyến bàn giao của 6 nhân viên số**, chọn tuyến theo kết quả chuyên môn hoặc chỉ định DW, username GitHub hay đồng nghiệp nội bộ có quyền trong dự án. DW nhận cần đang hoạt động. Tuyến tự động của DW-T02 tiếp tục dùng **Cấu hình bug DW-T02**, mặc định là DW-L01; tùy chọn tự cập nhật bug bật mặc định.
6. Mở **Phối hợp** để theo dõi bàn giao giữa đồng nghiệp, lọc theo dự án hoặc chọn **Cần tôi xử lý**. Người nhận nội bộ tiếp nhận rồi ghi kết quả để hoàn tất; chủ sở hữu hoặc người giao việc trong dự án có thể thực hiện thay. **Thông báo** tiếp tục hiển thị việc cần bổ sung, lỗi và yêu cầu duyệt.

DW nhận diện loại việc qua nhãn thông thường và các mục trong mô tả issue. Nhãn `dw:*` là cách chỉ định đích danh khi cần. Với kho vừa kết nối, hệ thống ghi nhận backlog hiện có làm mốc. Issue mới hoặc thay đổi sau khi kích hoạt được xét để tự cập nhật. Nhãn định tuyến có thể đưa một issue tồn sẵn vào hàng đợi.

| DW | Dấu hiệu nhận việc | Nhãn định tuyến tùy chọn | Đầu ra |
| --- | --- | --- | --- |
| DW-A02 | Lỗi chạy automation | `dw:a02` | Phân loại test fail, nhóm lỗi, bằng chứng và bước xác minh |
| DW-A01 | Testcase đã duyệt hoặc bằng chứng bảo trì automation | `dw:a01` | Thay đổi automation trong repo, kết quả chạy kiểm tra và PR; bản nháp nếu dự án tắt triển khai hoặc dùng dữ liệu mẫu |
| DW-T01 | Story, feature, requirement hoặc acceptance criteria | `dw:t01` | Test case, test data tổng hợp và regression checklist |
| DW-T02 | Bug hoặc defect | `dw:t02` | Bug report chuẩn hóa từ ghi chú, log hoặc mô tả bằng chứng |
| DW-M01 | Kế hoạch release hoặc tổng hợp tuần | `dw:m01` | Test plan, coverage, ưu tiên risk và tóm tắt chất lượng |
| DW-L01 | Triage, bàn giao từ Bug Writer hoặc tổng hợp ngày | `dw:l01` | Triage, ứng viên trùng, review testcase và daily |

DW-A01 cần framework trong cấu hình dự án và testcase đã được chấp thuận cho automation, hoặc bàn giao bảo trì có bằng chứng từ DW-A02. Tuyến tự động chuyển test của DW-T01 đến DW-L01 review; khi kết quả chuyên môn là chấp thuận và đủ bối cảnh, DW-L01 bàn giao đến DW-A01. Quyết định chuyên môn của DW hiển thị riêng với quyết định của người duyệt. Issue hỗ trợ nhãn duyệt automation như `dw:approved-testcase`. Với giao tay, Work Assigner dùng trường xác nhận tương ứng. Khi được phép triển khai, DW-A01 đọc code dự án và dùng framework hiện có để sửa script, chạy kiểm tra rồi mở PR để review.

Tuyến mặc định của DW-M01 chuyển kế hoạch, coverage và risk đến DW-L01. DW-A02 chuyển bug sản phẩm có căn cứ đến DW-T02, lỗi automation hoặc flaky đến DW-A01, còn hạ tầng hay nguyên nhân chưa rõ đến người duyệt. DW-A01 bàn giao PR và kết quả kiểm tra đến người duyệt automation; nếu test vẫn lỗi sau giới hạn sửa thì chuyển kết quả chạy thật cùng draft PR đến DW-A02 phân tích. Kết quả cuối của DW-L01 đến người duyệt được bổ nhiệm. DW-T02 dùng người nhận trong cấu hình bug khi chọn tuyến tự động. Có thể đổi tuyến từng vai trò mà không cần giao tay mỗi công việc.

Màn hình **Phối hợp** và chi tiết công việc lưu trạng thái tiếp nhận, đang xử lý, hoàn tất hoặc hủy. DW tự nhận từ hàng đợi và runtime cập nhật tiến độ. **Đã giao trên GitHub** xác nhận việc giao issue ngoài hệ thống, chưa phải xác nhận tiếp nhận hoặc hoàn tất của người dùng GitHub. Công việc và bản nháp liên quan được mở từ từng bàn giao; danh sách tự làm mới mỗi 5 giây khi không có hộp thoại đang mở.

Với bug mới hoặc thay đổi và đủ thông tin, controller cập nhật phần báo cáo chuẩn hóa trong issue GitHub, giữ ghi chú gốc, rồi xác nhận giao GitHub assignee hoặc tạo ca cho DW nhận bàn giao. Nếu thiếu thông tin hoặc xảy ra lỗi, workbench hiển thị trạng thái và thông báo để xử lý. Nút **Kiểm tra GitHub ngay** hỗ trợ kiểm tra ngoài lịch.

Nút dữ liệu mẫu tạo issue snapshot local với nguồn `sample`, dùng Codex CLI thật. DW-A01 chỉ soạn bản nháp cho dữ liệu mẫu, không chạy repo hoặc mở PR. Dữ liệu mẫu không tạo issue trên GitHub. Giao tay dùng nguồn `manual`. `github` chỉ được gắn cho issue đọc từ repo đã cấu hình.

## DW-A01 triển khai automation

Mỗi công việc thật dùng checkout riêng và nhánh `codex/dw-a01/<job_id>` trong repo PM đã gán. DW-A01 đọc các file framework/test được Git theo dõi, sửa trong phạm vi cho phép và giữ nguyên checkout làm việc của người dùng. Nhánh gốc để trống sẽ dùng default branch của repo; `workdir` mặc định là `.`. Phạm vi mặc định gồm `tests/**`, `test/**`, `e2e/**`, `automation/**`, `src/test/**`; PM có thể sửa để khớp dự án.

Hai trường lệnh nhận JSON là mảng các argv. Mỗi argv bắt đầu bằng tên chương trình rồi đến từng tham số. Ví dụ lệnh chuẩn bị `[["npm", "ci"]]`, lệnh kiểm tra `[["npx", "playwright", "test"]]` hoặc `[["python", "-m", "pytest", "tests"]]`. Để trống hoặc `[]` để dùng nhận diện Playwright/Pytest từ repo. Framework khác cần đặt lệnh cụ thể. Không nhập chuỗi shell như `"npm ci && npm test"`; controller chạy argv trong thư mục đã kiểm tra và không nhận lệnh tác nghiệp do AI hoặc issue tự đề xuất.

Mặc định mỗi lệnh có timeout 600 giây và tối đa 2 vòng sửa sau lượt kiểm tra đầu tiên, có thể đặt từ 0 đến 3. Kết quả process, mã thoát và log thực tế là bằng chứng xác minh. DW-A01 dùng lỗi đã ghi nhận để sửa tiếp trong giới hạn. Khi checks đạt, controller commit, push và mở PR sẵn sàng review. Khi test vẫn fail/timeout sau giới hạn sửa, controller mở draft PR kèm kết quả chạy thật rồi bàn giao DW-A02. Thiếu đầu vào, phạm vi hoặc cấu hình bắt buộc sẽ yêu cầu bổ sung. DW không merge PR.

Chi tiết công việc hiển thị phase, repo, nhánh thay đổi/base, commit, vòng sửa, PR, từng lệnh đã chạy, mã thoát và nhật ký đã che dữ liệu nhạy cảm. Kết quả theo phiên bản giữ bản chụp bằng chứng của lần chạy. Các bản nháp cũ chưa có bằng chứng thực thi vẫn cần review và xác minh; bật triển khai không làm các kết quả cũ trở thành đã kiểm tra.

Người nhận bàn giao từ DW-A01 có thể chọn **Yêu cầu sửa script** khi phần việc đang chờ tiếp nhận hoặc đang xử lý, rồi ghi nội dung cần sửa. DW-A01 nhận lại cùng công việc, cập nhật code và chạy kiểm tra trên cùng nhánh/PR; không tạo PR mới và không tự merge. Bàn giao cũ chuyển thành **Đã chuyển lại cho DW**, không được tính là hoàn tất hoặc đang chờ người nhận xử lý. Khi có phiên bản đã sửa, DW-A01 tạo bàn giao mới kèm bằng chứng kiểm tra để người nhận review tiếp.

Sau khi DW-A01 mở PR, service nền đọc GitHub PR review theo chu kỳ kiểm tra của dự án, kể cả khi đóng trình duyệt. Cấu hình `automation.monitor_reviews` mặc định là `true`, `automation.reviewers` mặc định là `[]`. Hệ thống chỉ tự nhận formal review `CHANGES_REQUESTED` từ tài khoản loại User có quan hệ OWNER, MEMBER hoặc COLLABORATOR trong repo, hoặc username được PM thêm rõ ràng vào danh sách tin cậy. Reviewer bổ sung được quyền yêu cầu DW-A01 tự sửa. Bình luận issue, review chỉ nhận xét, review chưa gửi, bot và reply của người khác không mặc định tạo lượt sửa. Inline comments chỉ được nhận khi thuộc chính review đó và do cùng reviewer viết.

Review được lưu theo ID và nội dung để polling hoặc khởi động lại không tạo lượt trùng. Các yêu cầu mới được gộp vào lượt sửa của cùng công việc, nhánh và PR; review đến trong lúc đang sửa được giữ cho lượt tiếp theo. Trước khi công bố thay đổi, controller kiểm tra lại review còn hiệu lực và binding repo/base/head. Review đã rút hoặc thay đổi có thể thu hồi lượt đang chờ. Nếu đã có patch/commit, hoặc head PR bị thay đổi ngoài checkpoint của công việc, hệ thống giữ bằng chứng và yêu cầu đối soát. Tắt theo dõi review, tạm dừng theo dõi dự án hoặc bổ nhiệm, hay đổi repo sẽ chặn xếp lượt sửa mới.

Chi tiết công việc hiển thị trạng thái theo dõi review, lần đọc gần nhất, số yêu cầu chờ, reviewer, lỗi và liên kết review thật. Có thể mở danh sách review đã ghi nhận để xem nội dung trích dẫn và commit liên quan. Review chấp thuận, PR đã merge và PR đã đóng là các trạng thái riêng. Có review chấp thuận chưa xác nhận PR đã merge hoặc đã thỏa mọi điều kiện bảo vệ nhánh; DW không tự merge PR.

Sổ lần chạy lưu trạng thái checkout, commit, push và PR để tiếp tục sau gián đoạn. Push không force; PR được tìm lại theo nhánh và dấu thao tác trước khi tạo để tránh trùng khi mất phản hồi. PR đã được xác nhận vẫn giữ trong hồ sơ nếu repo, nguồn hoặc bổ nhiệm đổi giữa chừng. Công việc cần đối soát hiển thị lỗi để phụ trách kỹ thuật kiểm tra và tiếp tục bằng đúng nhánh/PR đã lưu. Tắt theo dõi, pause DW hoặc thay đổi phạm vi dự án sẽ chặn tiếp tục thao tác và hủy tiến trình đang chạy.

## DW-A02 tự theo dõi GitHub Actions

Sau khi PM gán repo và bổ nhiệm A02, service tự nhận run mới kết thúc lỗi, lấy job/bước/log và giao A02 phân tích bằng Codex CLI. Không cần nhập lệnh cho từng run. Trong **Sửa cấu hình → DW-A02 theo dõi GitHub Actions**, `actions.enabled` mặc định bật, `actions.workflow_ids=[]` nhận mọi workflow; có thể giới hạn bằng workflow ID. Service chỉ nhận run tạo từ thời điểm gán repo, giữ các run chưa kết thúc và snapshot chờ qua restart. Attempt mới được ghi nhận riêng và thu hồi quyền sửa từ attempt cũ.

A02 bàn giao lỗi automation có căn cứ cho A01, lỗi sản phẩm cho T02, hạ tầng/chưa rõ cho Validator. T02 soạn báo cáo rồi tạo issue và bàn giao theo cấu hình bug của dự án. Nếu mất phản hồi tạo issue, hệ thống tiếp tục đối soát cùng operation; nút chạy lại không tạo operation mới. Issue được xác nhận không bị tự đưa lại vào inbox chỉ vì nó vừa được tạo; các thay đổi thật của người dùng vẫn được xử lý.

A01 chỉ triển khai sửa CI khi checkout khớp nhánh và commit của run. Nguồn fork, PR hoặc sự kiện gián tiếp cần Validator xác minh; pilot tự cấp quyền sửa/công bố từ `push`, `schedule`, `workflow_dispatch` trong cùng repo. Giả thuyết flaky thiếu lần thành công cùng commit/workflow được chuyển người phụ trách. Metadata so sánh chưa chứng minh môi trường và test data giống nhau.

Workbench hiển thị trạng thái theo dõi, lần đọc, lỗi, run gần đây và evidence trong từng việc. Log bị thiếu/rút gọn được ghi rõ. Adapter chỉ tải tối đa 20 log job lỗi, mỗi phản hồi tối đa 1 MiB, đoạn lưu tối đa 32.768 ký tự/job và 262.144 ký tự/snapshot; che credential và loại escape sequence. Dùng **GitHub CLI 2.97 trở lên** để đọc log bằng `gh api --allow-escape-sequences` qua pipe giới hạn. Run được đọc trước/sau để tránh trộn attempt. Không tự rerun workflow.

Discovery chia cửa sổ khi backlog vượt 1.000 run; cursor chỉ tiến sau khi metadata đã lưu. Nếu hơn 1.000 run cùng nằm trong khoảng thời gian nhỏ nhất còn tiến được, hoặc vượt timeout/giới hạn phân trang, trạng thái báo lỗi và giữ cursor để đối soát. Lỗi discovery không chặn các snapshot đã lưu chờ xử lý.

Xem [SRS bổ sung A02](docs/SRS-A02-Actions-v0.4.md) và [kết quả kiểm chứng](docs/verification/2026-11-25-a02-actions.md). Smoke tái lập: `python -m scripts.smoke_ci --directory ABSOLUTE_NEW_WRITABLE_DIRECTORY`; smoke dùng Codex/Git/pytest thật và giả lập mọi thao tác GitHub.

## Người dùng và phân quyền

Tài khoản ban đầu `admin` có đủ bốn vai trò và phạm vi mọi dự án để thiết lập pilot. Tạo tài khoản theo tên người trước khi vận hành với team.

```powershell
.venv\Scripts\python.exe -m app.manage add-user --id lead --name "Test Lead" --roles assigner,validator --projects PROJECT_ID
.venv\Scripts\python.exe -m app.manage add-user --id pm --name "Project Manager" --roles owner,assigner --projects "*"
.venv\Scripts\python.exe -m app.manage reset-token --id admin
```

CLI hiển thị token mới một lần cho người quản trị. Đổi token thu hồi các phiên đăng nhập của tài khoản đó. Token được băm trong SQLite. Vai trò `technical` được dừng hoặc tiếp tục DW. Validator chỉ duyệt ca được giao trong đúng dự án. Khi quá SLA, ca chuyển sang người dự phòng và ghi audit. SLA của bản pilot tính theo giờ thực, cần cấu hình lịch làm việc để đáp ứng SLA theo giờ công trong SRS.

## Hành vi vận hành

- Hàng đợi, đầu ra và review lưu SQLite. Lượt đồng bộ lặp lại cùng snapshot được chống trùng. Source mới vô hiệu hóa các ca đang mở từ snapshot cũ.
- Từng dự án giữ hồ sơ DW và quyền riêng. Pause chặn nhận xử lý mới và hủy tiến trình AI đang chạy của DW đó. Dừng tiến trình server và chạy lại sẽ khôi phục ca bị gián đoạn.
- Bản nháp có phiên bản. Hai quyết định duyệt đồng thời chỉ một quyết định có hiệu lực. Bàn giao thủ công yêu cầu duyệt. Bàn giao tự động trong đội lưu quyết định chuyên môn, kết quả gửi và receipt của đồng nghiệp trong lịch sử xử lý.
- Công việc tự động gặp lỗi CLI được thử lại tối đa ba lần với khoảng chờ tăng dần, sau đó thông báo cho người phụ trách. Ghi GitHub và xác nhận bàn giao có bộ đếm thử lại riêng. Kết quả đã được GitHub xác nhận được giữ để tiếp tục bàn giao local bằng cùng mã thao tác.
- Codex nhận snapshot issue và framework notes qua stdin trong thư mục riêng, shell tool và web search tắt, bỏ cấu hình cá nhân và phiên tạm thời. Codex tạo kết quả JSON theo schema. Với DW-A01 triển khai repo, controller cung cấp các file code cần thiết, kiểm tra hash/phạm vi trước khi ghi và chạy lệnh dự án bằng argv. Controller dùng GitHub CLI cho các thao tác GitHub đã được cho phép.
- Cập nhật GitHub dùng kiểm tra nguồn trước và sau mỗi thao tác. Khoảng thời gian giữa đọc và ghi vẫn có thể trùng với chỉnh sửa từ bên ngoài. Xung đột được ghi nhận để người phụ trách đối soát. Người nhận GitHub được thêm vào assignees hiện có. Bàn giao tới DW được ghi trong issue và tạo thành phần việc trong workbench.
- Lịch sử theo dõi giữ mốc đọc thành công theo từng repo. Lỗi kết nối đầu tiên và việc đổi repo đều giữ nguyên nguyên tắc lấy backlog cũ làm mốc. Dữ liệu đã xử lý giữ dấu vết theo nội dung nghiệp vụ để thay đổi framework hoặc người nhận tương lai không phát hành lại bug cũ.
- Bộ lọc che một số dạng token, bearer và password trước khi đưa vào AI. Phân loại dữ liệu và quyền gửi tới Codex cần được dự án xác nhận. Ảnh và tệp đính kèm ngoài issue body cần bổ sung mô tả hoặc trích xuất văn bản vào đầu vào.

## Kiểm tra

```powershell
.venv\Scripts\python.exe -m pytest tests -q --basetemp .pytest_cache/local-run
.venv\Scripts\python.exe -m compileall -q app
node --check web/app.js
```

API có tại [OpenAPI local](http://127.0.0.1:8765/docs). Công cụ tích hợp local có thể dùng `Authorization: Bearer TOKEN` hoặc cookie phiên từ màn hình đăng nhập.

## Phạm vi bản pilot

Các lượt AI chạy tuần tự. Sáu DW phối hợp qua tuyến dự án và sổ bàn giao; DW-T02 cập nhật vùng báo cáo bug hoặc tạo issue từ phát hiện CI đã chuẩn hóa, các DW khác công bố kết quả/bàn giao theo nguồn. DW-A01 đọc repo, sửa automation, chạy kiểm tra và mở PR; DW-A02 tự theo dõi Actions theo mô tả trên. Merge, sửa pipeline, SSO, lịch làm việc theo ca, chính sách lưu giữ tự động và tải attachment cần các đợt triển khai tiếp theo theo SRS.

Mốc tiếp theo là pilot trên repo thật do PM gán, xác nhận quyền, framework/lệnh test, nguồn CI, người nhận và chất lượng phối hợp.

Repo thật sẽ do PM gán khi có dự án; hiện chưa có repo dự án thật được chỉ định. Đợt25/11 đạt 530 test toàn hệ thống và 114 test CI tập trung sau các sửa cuối. Smoke Codex thật đã thực hiện A02→A01 sửa test/chạy đạt/công bố PR và A02→T02 chuẩn hóa/công bố issue/bàn giao L01, mọi effect GitHub qua facade. Xem [kiểm chứng A02](docs/verification/2026-11-25-a02-actions.md), [kiểm chứng PR review](docs/verification/2026-11-24-pr-review-followup.md) và [lộ trình hiện hành](docs/ROADMAP.md). Quyền và lệnh của repo dự án thật cần được xác minh khi PM kết nối repo đó.

Tài liệu kỹ thuật tham khảo cho adapter là [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive/), [Codex configuration reference](https://developers.openai.com/codex/config-reference/) và [GitHub CLI API](https://cli.github.com/manual/gh_api).
