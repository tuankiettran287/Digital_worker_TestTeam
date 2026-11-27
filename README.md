# Digital Worker cho team Testing

Bảy nhân viên số tự theo dõi công việc của repo được PM gán, phối hợp Testing trong workspace và xuất file báo cáo. **GitHub mặc định chỉ đọc**: lấy issue, code và bằng chứng CI; không cần quyền push, sửa issue hay tạo PR. Codex CLI là phần AI; runtime quản lý phân công, nguồn, review, bàn giao và vòng sửa có giới hạn.

Có thể nhập `QTrieu0610/tieru-agent`, `https://github.com/QTrieu0610/tieru-agent` hoặc URL clone GitHub. Hệ thống lưu về `owner/repo`. Repo riêng tư cần tài khoản GitHub CLI của backend có quyền đọc; đăng nhập dashboard và tài khoản GitHub là hai danh tính độc lập.

## Cấu trúc dự án

```text
Digital_worker/
├── frontend/
│   ├── public/             # HTML, CSS, JavaScript của dashboard
│   └── tests/              # Kiểm thử giao diện bằng Node
├── backend/
│   ├── app/                # FastAPI, runtime DW, Codex/GitHub/Gmail
│   ├── tests/              # Kiểm thử Python và fixture
│   ├── scripts/            # Smoke test và công cụ kiểm chứng
│   ├── configs/            # Cấu hình dự án mẫu
│   ├── run.py              # Chạy module backend từ thư mục gốc
│   └── requirements.txt    # Dependency Python
├── docs/                   # SRS, thiết kế, sơ đồ và evidence
├── .agents/skills/         # Skill của 7 DW
├── data/                   # Dữ liệu local, không đưa lên Git
├── .env                    # Cấu hình local, không đưa lên Git
├── .venv/                  # Môi trường Python local
├── dw.ps1                  # Tiện ích chạy module: .\dw.ps1 -m app.worker_cli ...
└── start-demo.ps1           # Khởi động demo UI và runtime nền
```

Hai phần mã nguồn chính là `frontend` và `backend`. Backend phục vụ giao diện cùng origin: `/` là dashboard, `/static` là asset trong `frontend/public`, `/api` là API. Không cần chạy thêm frontend dev server hoặc bước build. Các script ở thư mục gốc tự chọn đường dẫn mới; `requirements.txt` ở gốc là shortcut tới dependency backend.

Dữ liệu, tài khoản, credential và `.env` được giữ tại chỗ. Đường dẫn cấu hình dữ liệu/mail tương đối tính từ thư mục gốc. Chạy lệnh quản trị bằng `dw.ps1 -m MODULE`: file argument tương đối cũng tính từ gốc. Nếu chạy Python trực tiếp trong `backend`, dùng `..\.venv\Scripts\python.exe -m app.worker_cli ...`.



## Demo qua UI — Microsoft Fluent + liquid glass

Dashboard lấy bố cục và cách điều hướng theo [Microsoft Fluent](https://fluent2.microsoft.design/layout), kết hợp lớp kính trong, nền dịu và chiều sâu bề mặt. Tổng quan tập trung vào hồ sơ đang mở, việc chờ con người, kết quả đã xác minh, vòng phối hợp và trạng thái của 7 DW. Tab Đội ngũ, Dự án, Cuộc họp, Phối hợp và Thông báo giữ các thao tác làm việc thực tế.

```powershell
.\start-demo.ps1
```

Mở **[http://127.0.0.1:8765](http://127.0.0.1:8765)**, đăng nhập bằng `username` và `password` trong file local `data/ui-demo/bootstrap-login.json`. File được bảo vệ quyền truy cập và chỉ tạo mật khẩu ban đầu một lần. Profile này dùng dữ liệu riêng tại `data/ui-demo` và **tắt gửi mail**, kể cả khi môi trường đã cấu hình Gmail. Không tạo issue giả, không seed số liệu hoặc bỏ qua đăng nhập. Các DW vẫn được service xử lý khi đóng tab UI.

Khi truy cập bằng Dev Tunnel/reverse proxy, đặt đúng một origin trong `.env`, ví dụ `DW_PUBLIC_ORIGIN=https://your-tunnel-8765.asse.devtunnels.ms`, rồi dừng/chạy lại `start-demo.ps1`. Không thêm path hoặc wildcard. Backend hỗ trợ tunnel chuyển Origin về HTTP localhost trong khi giao thức chuyển tiếp là HTTPS, nhưng chỉ cho hostname public đã cấu hình và đúng authority/port nội bộ. Các origin khác vẫn bị chặn. Cookie đăng nhập qua HTTPS có `Secure`; đăng nhập local vẫn hoạt động. Launcher dùng keep-alive 65 giây để tránh đường tunnel dùng lại kết nối backend đã hết hạn. Xem [kiểm chứng đăng nhập qua tunnel](docs/verification/2026-11-27-devtunnel-login.md).

```powershell
# Dùng cổng hoặc thư mục dữ liệu khác; không chạy hai runtime trên cùng dữ liệu.
.\start-demo.ps1 -Port 8766 -DataDir data/ui-demo-other
.\start-demo.ps1 -Stop
```


## Đưa đội ngũ vào dự án

1. Tạo dự án, nhập link repo thực tế; có thể để trống khi chuẩn bị. Không mặc định lấy backlog từ repo source của hệ thống.
2. DW tự đọc repo và dùng Codex CLI khảo sát framework/ngôn ngữ/cấu trúc test; xem kết quả tại **Framework kiểm thử · Nhận diện tự động**. Không cần nhập ghi chú framework. Trong Nâng cao có thể đặt phạm vi automation, lệnh riêng, timeout và số vòng sửa khi dự án có quy ước đặc biệt.
3. Bổ nhiệm DW và chọn Business Owner, Work Assigner, Validator, người dự phòng và Technical Owner. Một DW có thể làm nhiều dự án; cấu hình và dữ liệu tách theo dự án.
4. Giữ **Tự theo dõi và làm việc** và **Đội ngũ tự phối hợp và bàn giao** bật. Runtime đọc GitHub theo chu kỳ và nhận hàng đợi kể cả khi đóng trình duyệt. **Đọc GitHub** giúp kiểm tra ngoài lịch.
5. Khi cần xác nhận test case, Work Assigner/Owner bổ sung và duyệt ngay trong workspace. Không phải thêm nhãn trên GitHub để tiếp tục luồng chỉ đọc.
6. Mở công việc để tải **MD / HTML / ZIP**, hoặc vào dự án chọn **Tải bộ báo cáo ZIP**.

Chưa có repo, bổ nhiệm hoặc dữ kiện thì UI hiển thị trạng thái thực tế. Không tạo issue hay số liệu giả trong demo. Mail đang tắt trong profile demo.

## Tự nhận diện framework

Sau khi gán repo và bật tự theo dõi, hệ thống khảo sát checkout riêng ngay cả khi chưa bổ nhiệm DW. Controller đọc manifest/config và mẫu test có giới hạn, Codex CLI phân tích bằng chứng và lưu kết luận kèm commit/file nguồn. Bước khảo sát không chạy setup/test hoặc ghi GitHub, không tạo job nghiệp vụ và không chặn tiếp nhận issue/CI. Các lượt AI vẫn tuần tự.

Trang dự án hiển thị framework/ngôn ngữ/thư mục và **Căn cứ và kết luận khảo sát**. Kết quả được lưu qua restart và dùng cho công việc, bàn giao và cuộc họp của các DW. Ghi chú cũ được giữ để tương thích nhưng không còn ô bắt nhập trên UI. Lỗi đọc/AI hiển thị rõ và được thử lại sau khoảng chờ.

A01 nhận diện lại metadata trên checkout của chính công việc trước khi chọn lệnh. Hiện tự nhận diện các suite Playwright, Vitest, Jest, Cypress, Mocha, pytest, unittest, JUnit/TestNG qua Maven và .NET test từ manifest/bằng chứng tương ứng. Lệnh đã cấu hình trong Nâng cao được ưu tiên; AI không trực tiếp đưa lệnh tùy ý vào executor. Repo có nhiều suite chưa rõ đích sẽ yêu cầu chọn thư mục/lệnh; chưa có bằng chứng framework thì báo rõ và phân tích phương án, không giả định đã có test.

Khảo sát onboarding được cache theo repo/nhánh/thư mục và ghi commit đã đọc; đổi binding làm nhận diện lại. A01 luôn đọc checkout công việc, không dùng kết luận cache thay cho bằng chứng ở commit đang kiểm tra. Quyền sửa file vẫn theo cấu hình dự án. Với package manager hoặc lệnh native chưa hỗ trợ tự chạy trên môi trường hiện tại, cấu hình argv riêng trong Nâng cao. Xem [kiểm chứng tự nhận diện](docs/verification/2026-11-27-auto-framework.md).

## Luồng hoạt động của 7 DW

Đội ngũ theo đến cùng một hồ sơ gốc có nguồn, trách nhiệm, các bước và bằng chứng. Không ép mọi việc qua cả bảy DW. Kết quả của một DW, test pass, bàn giao và xác minh hồ sơ là các mốc riêng.

```mermaid
flowchart TD
    pm["PM gán repo và người phụ trách"] --> observe["Runtime đọc issue và CI, đối chiếu nguồn"]
    pm --> survey["DW tự khảo sát và nhận diện framework bằng Codex CLI"]
    survey -.-> queue
    observe --> queue["Chống trùng và nhận việc theo bổ nhiệm"]
    queue --> m01["M01: chiến lược, coverage và risk"]
    queue --> t01["T01: thiết kế test case và data"]
    queue --> t02["T02: chuẩn hóa bug trong workspace"]
    queue --> a02["A02: phân tích bằng chứng test fail"]
    m01 --> l01["L01: review, triage và điều phối nội bộ"]
    t01 --> l01
    t02 --> l01
    a02 -->|"Product bug"| t02
    a02 -->|"Automation có đủ điều kiện"| a01["A01: sửa script local theo framework"]
    l01 -->|"Test case được duyệt và đủ điều kiện"| a01
    l01 -->|"Cần chỉnh test case"| t01
    l01 -->|"Thiếu dữ kiện hoặc cần quyết định"| human["Người được phân công phản hồi trong workspace"]
    human --> queue
    queue --> p01["P01: theo dõi cam kết, blocker và báo cáo"]
    p01 --> human
    a01 --> reports["Lưu kết quả và file báo cáo"]
    l01 --> reports
    m01 --> reports
    t01 --> reports
    t02 --> reports
    a02 --> reports
    p01 --> reports
    reports --> observe
```

[Mở sơ đồ đội ngũ dạng SVG](docs/assets/read-only-team-flow.svg).

Với dự án chỉ đọc, backlog issue đang mở có sẵn được xét tiếp nhận ngay khi kết nối, theo luật định tuyến và bổ nhiệm. Đồng bộ không đồng nghĩa mọi issue đã chạy xong. Theo dõi Actions vẫn nhận run/attempt đủ điều kiện từ mốc gán repo, không tự rerun workflow. M01/P01 làm theo phân công/lịch thực tế, không tự tạo thêm việc sau mỗi bước chỉ để biểu diễn hoạt động.

```mermaid
flowchart TD
    approved["Test case được duyệt và nguồn còn hiệu lực"] --> code["A01 nhận diện framework, đọc code và sửa script local"]
    code --> checks["Chạy lệnh test của dự án"]
    checks --> result{"Kết quả có bằng chứng"}
    result -->|"Pass"| local["Lưu commit local, patch và kết quả test"]
    result -->|"Fail hoặc timeout"| analyze["A02 phân loại nguyên nhân từ log và checkpoint"]
    analyze -->|"Automation"| same["Còn lượt sửa: phản hồi về cùng A01 job và checkout"]
    same --> code
    analyze -->|"Product bug"| bug["T02 viết bug report, L01 review"]
    analyze -->|"Cần hỗ trợ"| owner["Hạ tầng, chưa rõ hoặc hết lượt: người phụ trách xử lý"]
    local --> files["Xuất MD, HTML và ZIP"]
    bug --> files
    owner --> files
    files --> verify["Validator xem evidence và xác minh hồ sơ"]
    verify -->|"Cần bổ sung"| owner
    verify -->|"Đủ bằng chứng"| done["Hồ sơ verified, tiếp tục theo dõi nguồn"]
```

[Mở sơ đồ vòng kiểm thử dạng SVG](docs/assets/read-only-testing-loop.svg).

Vòng A01 → A02 → cùng A01 giữ checkpoint local, source lineage, project/role, approval và test commands. Tối đa hai lượt phản hồi A02; mỗi execution còn chịu `max_fix_rounds` của dự án và chuỗi bàn giao tối đa tám bước. Nguồn thay đổi, checkpoint cũ hoặc hết lượt tạo điểm dừng rõ người chịu trách nhiệm. Không tự nhận mọi lỗi là flaky hoặc tự xác nhận nghiệm thu.

| DW | Công việc và đầu ra |
| --- | --- |
| P01 Project Reporter | Tổng hợp status, cam kết, deadline, blocker và action theo hồ sơ thực tế. |
| M01 Test Strategist | Draft test plan/strategy, coverage matrix và ưu tiên theo risk. |
| L01 Triage & Review | Review test case/bug, triage và phản hồi hoặc bàn giao đúng chuyên môn. |
| T01 Test Designer | Test case, test data, regression checklist và sửa theo review. |
| T02 Bug Writer | Bug report có bước tái hiện, expected/actual, môi trường và thông tin còn thiếu. |
| A01 Script Builder | Sửa script trong checkout local, chạy test, lưu patch/commit và bằng chứng. |
| A02 Failure Analyst | Phân loại lỗi dựa trên evidence, phản hồi A01 hoặc chuyển T02/người phụ trách. |

## File báo cáo và trạng thái kết quả

Kết quả được tự lưu tại `<data-dir>/reports/<project-id>/<job-id>/v<version>/`. Profile UI demo dùng `data/ui-demo/reports`. Mỗi phiên bản có `report.md`, `report.html`, `report.zip` và manifest; ZIP chứa báo cáo cùng dữ liệu kết quả đã giới hạn và che credential, không chứa toàn bộ checkout.

Trong **chi tiết công việc**, tải từng phiên bản MD/HTML/ZIP. Trong **Dự án → Báo cáo kiểm thử**, tải ZIP của dự án. Download yêu cầu đăng nhập và quyền trong dự án, không đặt file dưới static public.

Báo cáo ghi riêng bản nháp/kết quả đã bàn giao, test pass/fail/chưa chạy, review và hồ sơ verified. Việc xuất file không tự hoàn tất hay xác minh hồ sơ. Công việc gặp lỗi vẫn có báo cáo hiện trạng/bằng chứng đã thu được. Bản cũ được đánh dấu khi không còn là artifact mới nhất.

## GitHub chỉ đọc và tương thích cấu hình cũ

`github_mode=read_only` là mặc định cho dự án mới và các dự án được chuyển từ schema cũ. T02 không sửa/tạo issue; team không ghi comment hay assignee; A01 không push/fork/tạo hoặc cập nhật PR. Tuyến cũ trỏ tới username GitHub được chuyển cho người phụ trách nội bộ để xử lý trong workspace. Xác nhận test case do Owner/Assigner ghi nhận kèm danh tính và snapshot nguồn.

Mã tích hợp công bố GitHub cũ vẫn được giữ cho dự án cấu hình rõ `github_mode=read_write`; đó không phải luồng mặc định trên UI hiện tại. Intent đã từng thử ghi từ cấu hình cũ được giữ để con người đối soát, không được biến thành bằng chứng remote thành công. Đổi chế độ hoặc repo vô hiệu hóa công việc mở thuộc cấu hình cũ.

## Cuộc họp ngay trong workspace — pilot bằng chat

Trong **Cuộc họp**, tạo phòng cho một dự án, ghi agenda và chọn DW có bổ nhiệm active. Con người gửi câu hỏi rồi chủ trì **mở vòng trao đổi**. Codex CLI tạo ý kiến thật cho từng DW theo chuyên môn, đọc được các phát biểu trước trong giới hạn context. UI thể hiện lượt đang chờ, đang suy nghĩ, đã đóng góp hoặc gặp lỗi. Các lượt AI vẫn chạy tuần tự trong hàng đợi nền, kể cả khi đóng tab.

```mermaid
flowchart TD
    host["Chủ trì chọn dự án, agenda và DW active"] --> room["Con người gửi câu hỏi trong phòng"]
    room --> round["Chủ trì mở vòng trao đổi"]
    round --> turn["DW đọc agenda, vai trò và trao đổi trước"]
    turn --> opinion["Codex CLI tạo ý kiến, câu hỏi và evidence"]
    opinion --> save["Lưu ý kiến và trạng thái lượt"]
    save --> remaining{"Còn DW trong vòng?"}
    remaining -->|"Có"| turn
    remaining -->|"Không"| decision{"Chủ trì điều phối"}
    decision -->|"Hỏi tiếp, tối đa 3 vòng"| room
    decision -->|"Kết thúc"| minutes["Chỉnh và xác nhận biên bản, quyết định, action"]
    minutes --> person["Việc con người: người nhận và deadline"]
    minutes --> job["Việc DW: queue nghiệp vụ với truy vết cuộc họp"]
    job --> review["Thực hiện, review, bàn giao và xác minh theo luồng hiện có"]
```

M01 đóng góp về risk/coverage; L01 về review/điều phối; T01 về thiết kế test; T02 về khả năng tái hiện bug; A01 về triển khai automation; A02 về evidence lỗi; P01 về blocker/cam kết. Khi thiếu repo, log hoặc yêu cầu, DW phải nêu giới hạn. Ý kiến chuyên môn không tự trở thành quyết định đã duyệt.

Chủ trì hoặc Owner/Work Assigner có quyền dự án xác nhận biên bản và action. Tạo việc cho DW còn yêu cầu quyền Owner/Assigner hiện tại; danh tính chủ trì không thay thế quyền giao việc. Action qua guard thông thường, có nguồn cuộc họp; giao A01 không tự cấp quyền duyệt test case hoặc merge. Lượt chat của A01 không chạy code hay mở PR. Các lượt phát biểu không được cộng thành hồ sơ/job nghiệp vụ trên dashboard. Bản thử này chỉ có chat; âm thanh và tích hợp Teams/Meet chưa thuộc phạm vi. Xem [sơ đồ SVG](docs/assets/native-meeting-flow.svg), [SRS phòng họp](docs/SRS-NATIVE-MEETINGS-v0.1.md) và [kiểm chứng](docs/verification/2026-11-27-native-meetings.md).


## Skill của từng DW

Hướng dẫn chuyên môn nằm trong 7 file `SKILL.md` tại `.agents/skills/dw-p01`, `dw-m01`, `dw-l01`, `dw-t01`, `dw-t02`, `dw-a01`, `dw-a02`. Mỗi skill có frontmatter cho Codex, chức trách, cách nhận việc, cộng tác, tiêu chí chất lượng và quy tắc bàn giao. Hồ sơ nhân viên và phân công dự án được lưu độc lập với các skill này.

Runtime đọc nội dung skill khi xử lý, kiểm tra mã băm đã ghi trong bối cảnh công việc rồi truyền nội dung tới Codex CLI. Mỗi phiên bản đầu ra giữ bối cảnh nhân viên, người nhận bàn giao, kinh nghiệm được duyệt và mã băm skill đã dùng. Có thể tải skill trực tiếp từ hồ sơ nhân viên. Thay đổi skill trong lúc ca đang xử lý sẽ yêu cầu chạy lại với phiên bản mới.


## Chạy local trên Windows

Cần Python 3.11 trở lên, Node.js, Codex CLI và GitHub CLI. Đăng nhập bằng `codex login` và `gh auth login` trên tài khoản được phép dùng dữ liệu dự án.

```powershell
cd F:\Digital_worker
.\start.ps1
```

Mở [workbench local](http://127.0.0.1:8765). Đọc tên đăng nhập và mật khẩu ban đầu từ `data/bootstrap-login.json`. Thư mục `data` lưu SQLite, phiên đăng nhập và credential local, được loại khỏi Git. Script chạy server trên loopback. Tắt bằng Ctrl+C, chạy lại cùng script để tiếp tục.

Có thể sao chép `.env.example` thành `.env` để đổi cổng, model, timeout hoặc thư mục dữ liệu. Các phiên DW dùng `codex exec` với cấu hình cá nhân được bỏ qua. Khi cần model cụ thể, đặt `DW_CODEX_MODEL` theo quyền của tài khoản.

Sau khi cài môi trường Python, chạy service nền để DW tiếp tục làm việc khi đóng trình duyệt. Nếu đang chạy `start.ps1` trên cùng cổng, dừng phiên đó bằng Ctrl+C trước.

```powershell
.\start-background.ps1
.\stop-background.ps1
```

Hai script hỗ trợ `-Port`. Tiến trình chỉ lắng nghe trên loopback. Nhật ký và bản ghi PID theo cổng nằm trong `data/background`. Script dừng xác minh tiến trình và cổng trước khi kết thúc service. Sau khi khởi động lại Windows, chạy lại script khởi động để tiếp tục theo dõi.


## Người dùng và phân quyền

Tài khoản ban đầu `admin` có đủ bốn vai trò và phạm vi mọi dự án để thiết lập pilot. Tạo tài khoản theo tên người trước khi vận hành với team.

```powershell
.\dw.ps1 -m app.manage add-user --id lead --name "Test Lead" --roles assigner,validator --projects PROJECT_ID
.\dw.ps1 -m app.manage set-password --id lead --login-name lead
.\dw.ps1 -m app.manage add-user --id pm --name "Project Manager" --roles owner,assigner --projects "*"
.\dw.ps1 -m app.manage set-password --id pm --login-name pm
.\dw.ps1 -m app.manage reset-token --id admin
```

`set-password` hỏi mật khẩu hai lần bằng nhập ẩn; mật khẩu từ 12 đến 128 ký tự. Trong UI, dùng **Đổi mật khẩu** để đổi bằng mật khẩu hiện tại. Đổi mật khẩu thu hồi phiên cũ, giữ phiên mới cho người đang đổi. Tên đăng nhập không phân biệt hoa/thường; mã danh tính và lịch sử được giữ riêng. Mật khẩu dùng PBKDF2-HMAC-SHA256 với salt riêng và giới hạn thử đăng nhập sai.

Token vẫn phục vụ CLI/tích hợp, không cần nhập token trên UI. CLI tạo/reset token hiển thị token mới một lần cho người quản trị. Đổi token thu hồi các phiên đăng nhập của tài khoản đó. Token được băm trong SQLite. Vai trò `technical` được dừng hoặc tiếp tục DW. Validator chỉ duyệt ca được giao trong đúng dự án. Khi quá SLA, ca chuyển sang người dự phòng và ghi audit. SLA của bản pilot tính theo giờ thực, cần cấu hình lịch làm việc để đáp ứng SLA theo giờ công trong SRS.

Một DW có thể được bổ nhiệm vào nhiều dự án cùng lúc. Mỗi dự án giữ repo, framework, quyền, tri thức và hàng đợi riêng; pause hoặc đổi cấu hình dự án A không đổi phân công ở B. Danh mục Dự án hiển thị số liệu từng dự án. Runtime hiện xử lý các lượt Codex tuần tự; bổ nhiệm nhiều dự án chưa có nghĩa chạy nhiều lượt AI đồng thời.


## Kiểm tra và giới hạn pilot

```powershell
.venv\Scripts\python.exe -m pytest
node --test frontend/tests/test_reports_ui.cjs frontend/tests/test_meetings_ui.cjs
# Smoke QA riêng: chạy Codex CLI, Git và pytest thật; không ghi GitHub.
.\dw.ps1 -m scripts.smoke_read_only --directory ABSOLUTE_NEW_WRITABLE_DIRECTORY
```

Đã kiểm chứng A01 sửa automation và chạy test thật bằng Codex CLI/Git/pytest, xuất MD/HTML/ZIP, không ghi GitHub hay gửi mail. Browser QA dùng dữ liệu riêng, nhận full URL và tải file qua UI. Xem [kiểm chứng GitHub chỉ đọc](docs/verification/2026-11-27-read-only-testing.md), [SRS hiện hành](docs/SRS-READ-ONLY-TESTING-v0.7.md), [lộ trình](docs/ROADMAP.md) và [kiểm chứng tunnel](docs/verification/2026-11-27-devtunnel-login.md).

Chưa có repo dự án thật được PM gán để nghiệm thu. Framework, lệnh, môi trường, quyền đọc repo/private CI và chất lượng đầu ra cần xác minh với dự án đó. Runtime pilot xử lý AI tuần tự; chưa chạy test song song nhiều dự án. Phòng họp hiện chỉ chat. Gmail/Outlook không tham gia demo UI.

Các SRS PR review/A02/Gmail cũ mô tả từng adapter và lịch sử kiểm chứng; khi khác với luồng mặc định, dùng SRS v0.7 ở trên. Tài liệu headless/mail vẫn ở [HEADLESS-OPERATIONS](docs/HEADLESS-OPERATIONS.md) và [GMAIL-MCP](docs/GMAIL-MCP.md).
