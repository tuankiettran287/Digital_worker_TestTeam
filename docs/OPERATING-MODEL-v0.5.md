# Đội ngũ Digital Worker — vận hành nền và email

Thiết kế ngày25/11/2026 theo yêu cầu mô hình nhân viên: một người quản lý làm việc với7 thành viên số. Mỗi thành viên có danh tính ổn định, chức trách, bổ nhiệm theo dự án, kế hoạch, inbox, lịch sử và người chịu trách nhiệm. UI cuộc gọi trong ảnh là minh họa cho đội ngũ; bản này vận hành bằng service, GitHub, CLI và email, chưa tích hợp tham gia cuộc gọi bằng giọng nói.

## Vai trò trong một ngày làm việc

| Thành viên | Chủ động theo dõi | Cam kết và cách phối hợp |
| --- | --- | --- |
| P01 — Project Reporter | Hồ sơ vấn đề gốc, cam kết, blocker và lịch báo cáo | Tổng hợp việc đã xác minh, đang chờ ai và action; gửi người quản lý được bổ nhiệm. |
| M01 — Test Strategist | Requirement/release, risk và kết quả hồ sơ | Đề xuất kế hoạch, coverage/risk; chuyển L01 theo dõi và cập nhật khi nguồn/kết quả thay đổi. |
| L01 — Triage & Review | Intake, test case chờ review, bug và kế hoạch | Review test → T01 sửa hoặc A01 thực hiện; triage → đúng chuyên môn/người phụ trách. |
| T01 — Test Designer | Requirement và phản hồi L01 | Thiết kế test/test data có truy vết; theo vòng review được giới hạn. |
| A01 — Script Builder | Test đã duyệt, bảo trì có căn cứ, PR review | Đọc repo, sửa script, chạy kiểm tra, công bố/cập nhật PR cùng job; giữ bằng chứng. |
| A02 — Failure Analyst | GitHub Actions lỗi, kết quả fail từ A01 | Phân biệt automation/sản phẩm/hạ tầng/chưa rõ; bàn giao cùng run/attempt/commit/log. |
| T02 — Bug Writer | Bug mới, phát hiện sản phẩm từ A02/L01 | Chuẩn hóa/công bố issue và bàn giao L01 hoặc người được cấu hình. |

PM gán repo/framework/lệnh và người giữ trách nhiệm khi có dự án. Một DW có thể làm nhiều dự án nhưng dùng đúng phạm vi và tri thức đã duyệt của từng dự án. Runtime kiểm tra nguồn/quyền; Codex CLI phân tích và soạn nội dung, không tự lấy người nhận từ log hay nội dung issue.

## Ba vòng vận hành

Vòng của mỗi nhân viên: **quan sát inbox và trách nhiệm → nhận việc → lập kế hoạch → thực hiện → kiểm tra → bàn giao → theo dõi phản hồi**. Kết quả, phản hồi và bản duyệt được giữ để lần sau không bắt đầu lại từ con số0.

Vòng của đội: **L01/M01 điều phối → chuyên viên thực hiện → review/test/CI → xử lý phần chưa đạt → xác minh kết quả → P01 báo cáo và M01 rà lại kế hoạch**. Không bắt mọi công việc đi tuần tự qua cả7 DW. Ví dụ requirement vào T01, CI fail vào A02, bug thô vào T02. Một DW bàn giao xong vẫn có thể còn hồ sơ gốc chờ người khác.

Vòng của hệ thống: **theo dõi nguồn/sự kiện → xếp việc bền vững → tác nghiệp → đối soát kết quả và hồ sơ → gửi email đúng người → tiếp tục theo dõi**. Giao việc và gửi mail không phụ thuộc trang web đang mở.

```mermaid
flowchart TD
    S["Issues · CI · PR review · lịch"] --> O["Service cập nhật inbox và hồ sơ gốc"]
    O --> D["DW nhận trách nhiệm và thực hiện"]
    D --> V["Kiểm tra bằng chứng và bàn giao"]
    V -->|"Có bước DW tiếp theo"| D
    V -->|"Cần người phản hồi / bị chặn"| M["Email cho người được phân công"]
    M --> H["Phản hồi qua GitHub hoặc CLI có xác thực"]
    H --> O
    V -->|"Các phần việc đã xong"| C["Chờ xác minh kết quả cuối"]
    C -->|"Có bằng chứng + xác nhận trách nhiệm"| F["Hồ sơ verified"]
    F --> R["P01 báo cáo · M01 rà lại kế hoạch"]
    R --> S
```

## Hồ sơ việc gốc và tiêu chí hoàn tất

`job.completed` là phần việc của một DW đã bàn giao; không đồng nghĩa bug đã sửa, PR đã merge hoặc release đã đạt chất lượng. Hồ sơ gốc theo dõi các bước xuyên suốt. Cập nhật cùng GitHub Issue hoặc attempt mới của cùng CI run giữ danh tính hồ sơ và lịch sử. Repo đổi sang nơi khác rồi quay lại là một đợt phân công mới.

| Trạng thái hồ sơ | Ý nghĩa |
| --- | --- |
| working | Còn việc DW đang xử lý hoặc chờ xử lý. |
| waiting_human | Cần dữ kiện, review hoặc người nhận bàn giao phản hồi. |
| blocked | Có ngoại lệ/bàn giao bị chặn; có bước, người xử lý và lý do. |
| awaiting_verification | Phần việc đã bàn giao, chưa có xác nhận kết quả cuối. |
| verified | Người chịu trách nhiệm đã ghi nhận xác minh và evidence; ghi rõ human_attestation. |
| superseded | Nguồn/phân công cũ không còn hiệu lực; giữ lịch sử. |

Hệ thống chưa tự chứng minh mọi kết quả nghiệp vụ từ CI. Người có trách nhiệm xác nhận cuối bằng evidence qua CLI; khi có việc mới, hồ sơ được đánh giá lại. Việc mở lại hồ sơ không tự tạo một nhiệm vụ sửa tùy ý: cần cập nhật Issue, PR review hoặc bổ sung/retry bước đang bị chặn.

Vòng T01↔L01, tự sửa/test A01 và PR review đã tự động hóa. A01→A02→A01 sau khi hết vòng sửa vẫn có thể phải chuyển Validator; chưa nới guard để tạo job/PR lặp. Mốc tiếp theo cho vòng này phải bảo toàn cùng PR, theo dõi tiến triển bằng evidence và có giới hạn rõ ràng.

## Email và cách con người phản hồi

Email gửi tới mailbox trên **tài khoản người được assign**: Validator của bước cần duyệt/bổ sung, người nhận receipt, người xử lý escalation, Technical Owner khi lỗi discovery, hoặc assignee của hồ sơ bị chặn/chờ xác minh. P01 gửi qua người được bổ nhiệm để review báo cáo. Không gửi từng bước nội bộ DW→DW thành một email riêng.

Mail có dự án, DW, việc cần làm, mã job/phiên bản/bàn giao, kết quả và evidence, link Issue/PR và lệnh CLI tương ứng. Với nguồn GitHub, người dùng bổ sung dữ kiện trên Issue hoặc review PR; service tự nhận thay đổi. Với nghiệp vụ nội bộ, dùng CLI review/receipt/retry/xác minh. Pilot chưa nhận lệnh qua email reply; không có link đăng nhập dashboard bắt buộc.

Mail chưa có địa chỉ giữ waiting_address; chưa bật/configure Gmail giữ waiting_configuration. `spooled` chỉ là file kiểm chứng local. Kênh `gmail_mcp` dùng OAuth và MCP server trong runtime; `accepted` xác nhận Gmail API đã nhận, kèm provider receipt. SMTP cũ là mode riêng. Mất phản hồi sau send intent hoặc crash ở thời điểm chưa rõ kết quả giữ uncertain, không tự gửi lại; admin đối soát và ghi lý do trước retry hoặc reconcile. Người nhận/quyền/phiên bản kết quả được kiểm tra lại ngay trước lệnh gửi. Xem [Gmail MCP](GMAIL-MCP.md).

## Phạm vi pilot

Một service sở hữu queue; các lượt AI hiện tuần tự. Chưa triển khai voice meeting, Outlook, email inbound, khởi động cùng Windows hoặc tự merge. Account/sender/recipient thực tế do admin cấu hình sau. Mục tiêu pilot là khả năng nhận việc, làm việc, bàn giao, theo dõi và báo đúng người có bằng chứng; không dùng hình avatar hoặc số lượng tiến trình để đánh giá tính tự chủ.
