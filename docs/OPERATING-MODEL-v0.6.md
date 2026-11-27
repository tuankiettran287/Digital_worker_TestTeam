# Đội ngũ Testing Digital Worker — UI và trách nhiệm xuyên suốt

Tài liệu lịch sử v0.6 ngày 27/11/2026, giữ để tham khảo luồng PR trước đây. Luồng mặc định hiện hành đã chuyển sang **GitHub chỉ đọc, Testing local và xuất file báo cáo**, theo [SRS v0.7](SRS-READ-ONLY-TESTING-v0.7.md) và [sơ đồ README](../README.md#luồng-hoạt-động-của-7-dw). Các đoạn tạo PR, ghi GitHub và baseline cũ bên dưới không áp dụng cho dự án read_only.

## Dự án là phạm vi làm việc

PM gán repo `owner/repo`, framework/lệnh test, nguồn CI và người giữ trách nhiệm cho **từng dự án**. Repo source của hệ thống không tự trở thành backlog. Các DW chỉ làm theo project, nguồn và bổ nhiệm còn hiệu lực; có thể tham gia nhiều dự án với dữ liệu cô lập.

Issue thật, thay đổi nội dung, CI fail, PR review và lịch là đầu vào. Khi kết nối lần đầu, runtime ghi nhận backlog cũ làm baseline; nhãn DW cho phép giao trực tiếp, nguồn/issue mới hoặc thay đổi đủ điều kiện được xử lý theo chính sách hiện hữu. Đồng bộ không có nghĩa đã xử lý mọi issue cũ. Không tạo issue/số liệu/mốc CI giả để lấp dashboard.

## Ba vòng gắn với một hồ sơ

| Vòng | Cách hoạt động | Khi cần con người |
| --- | --- | --- |
| Từng nhân viên | Theo dõi inbox → lập kế hoạch → làm việc → tự kiểm tra → bàn giao → theo dõi phản hồi. | Thiếu dữ kiện, hết lượt sửa, cần quyết định hoặc review. |
| Đội ngũ | Intake theo chuyên môn → review/kiểm tra → phản hồi đúng DW → cùng sửa đến bằng chứng cuối. | L01/Validator giải quyết mâu thuẫn, rủi ro hoặc nguồn không tin cậy. |
| Hệ thống | Quan sát nguồn → chống trùng → queue bền vững → đối soát → cập nhật hồ sơ/dashboard → quan sát tiếp. | Chủ sở hữu xác minh kết quả; lỗi vận hành có người chịu trách nhiệm. |

Không ép mọi công việc qua cả 7 DW. M01 phụ trách strategy/coverage/risk; L01 điều phối và review; T01 thiết kế; T02 chuẩn hóa bug; A01 thực hiện automation; A02 phân tích fail; P01 theo dõi cam kết toàn hồ sơ. P01/M01 nhận công việc theo phân công/lịch thực tế, không tự tạo job sau mỗi thay đổi chỉ để biểu diễn vòng lặp.

## Hợp đồng bàn giao

Mỗi bàn giao giữ project, nguồn gốc, artifact, người/DW nhận, việc cần làm và trạng thái tiếp nhận. Runtime chọn tuyến theo trách nhiệm và kết quả có evidence. Không lấy người nhận từ log hoặc chỉ từ văn bản của mô hình.

- Requirement: T01 → L01; cần sửa quay T01 tối đa 2 vòng; được duyệt có truy vết mới chuyển A01.
- Kế hoạch: M01 → L01; khi có kết luận requirements đủ căn cứ, L01 chuyển T01.
- Automation: A01 đọc repo/framework, sửa file trong phạm vi, chạy lệnh dự án, tạo PR và nhận review. Không tự merge.
- Lỗi: A02 phân loại dựa trên run/attempt/commit/log. Automation issue có đủ checkpoint chuyển A01; product bug chuyển T02 → L01 hoặc người được cấu hình; hạ tầng/unknown/nguồn PR không tin cậy cần người xác minh.

## Vòng sửa automation đã thực thi

`A01 test fail → A02 phân tích automation_issue → feedback bền vững → cùng A01 job được queued → sửa cùng nhánh/PR → kiểm tra lại`.

Chỉ áp dụng cho A02 trực tiếp nhận bàn giao từ failed/timeout execution của A01 với PR đã tồn tại. Kiểm tra lại repo, PR number/URL, branch, commit, revision, source lineage, project/role và CI guard. Không tạo A01 job hoặc PR mới cho vòng này. Receipt A02→A01 được ghi returned vì feedback đã được tiếp nhận; tránh tạo dependency cycle giữa hai job.

Tối đa 2 lượt phân tích A02 bổ sung; mỗi execution A01 vẫn chịu max_fix_rounds của dự án. Checkpoint cũ, nguồn thay đổi, không có tiến triển hoặc hết lượt tạo điểm dừng có người, lý do và PR để đối soát. Không tự khẳng định flaky; cần bằng chứng đối chiếu và các guard riêng. Ngân sách chuỗi bàn giao 8 bước vẫn có hiệu lực.

## Hoàn tất và mở lại

`job.completed` là một DW đã xong phần việc. Hồ sơ gốc còn working/waiting_human/blocked nếu bước tiếp theo chưa xong. `awaiting_verification` chỉ cho biết các phần việc đã bàn giao; không thay cho CI/review/merge/nghiệm thu.

UI cho người có quyền và trách nhiệm xem các bước, xác minh bằng kết quả cùng evidence, hoặc mở lại hồ sơ đã verified. Mở lại lưu lịch sử xác nhận trước và tiếp tục theo dõi; cần issue/review/dữ kiện cập nhật để phát sinh phần việc mới, không tự sinh nhiệm vụ tùy ý.

## Dashboard và demo

`start-demo.ps1` khởi động HTTP loopback với `data/ui-demo` và mail off trước khi background tasks chạy. Không seed dữ liệu; không bỏ xác thực. Worker vẫn quan sát queue/nguồn khi người dùng đóng trình duyệt. UI tự đọc lại trạng thái mỗi 5 giây, dừng thay nội dung khi người dùng đang mở dialog.

Tổng quan có bốn chỉ số thật, vòng phối hợp, 7 nhân viên và phân công, hồ sơ, việc cần phản hồi và timeline. Bộ chọn dự án giới hạn phạm vi. Hồ sơ/timeline bị giới hạn số hàng đọc; counters phản ánh toàn bộ phạm vi, không dùng sample. Các lượt AI vẫn tuần tự.

Gmail MCP, mail recipient membership và CLI headless được giữ; launcher demo buộc tắt outbound mail kể cả khi .env đã có credential. Bản demo không có flow gửi mail hoặc email inbound.

## Danh tính đăng nhập và nhiều dự án

UI dùng tên đăng nhập/mật khẩu; mã người dùng giữ lịch sử và phân quyền độc lập. File bootstrap local chỉ cấp mật khẩu lần đầu. Đổi mật khẩu yêu cầu mật khẩu hiện tại và thu hồi phiên cũ; bearer token vẫn dành cho CLI/tích hợp.

Một DW có nhiều bổ nhiệm ở nhiều dự án. Bổ nhiệm hàng loạt kiểm tra mọi cặp dự án/DW và mọi người chịu trách nhiệm trước khi commit, không ghi một phần. Gửi lại phân công đang hoạt động và giống nhau không tăng phiên bản, không thu hồi job. Thay đổi ở A không ảnh hưởng bổ nhiệm B. Các lượt AI vẫn chạy tuần tự trong runtime.

## Cuộc họp và việc được xác nhận

Phòng họp native thuộc một dự án và dùng chat. Chủ trì hoặc Owner/Assigner mở vòng, mỗi DW active có một lượt đóng góp rồi chờ vòng tiếp theo; tối đa ba vòng/phòng trong pilot. Codex CLI đọc agenda và transcript có giới hạn, nêu góc nhìn theo skill cùng dữ kiện/điểm chưa rõ. Queue lưu bền vững và xử lý tuần tự, không cần giữ tab mở.

`meeting_turn` được ràng buộc với DB phòng/lượt trước khi dùng prompt thảo luận. Nội dung không đi qua automation executor, review, ký duyệt tri thức hay bàn giao nghiệp vụ. Hoàn tất ý kiến và xếp lượt kế tiếp là cùng một transaction. Đổi dự án, bổ nhiệm, quyền người mở vòng hoặc kết thúc phòng loại lượt cũ; lỗi được lưu riêng, không phát email lỗi nghiệp vụ.

Biên bản/quyết định được đánh dấu nháp cho đến khi chủ trì xác nhận. Action cho DW cần quyền giao việc hiện tại và đi qua queue/guard bình thường; action cho con người lưu người nhận và deadline. Chỉ action này trở thành trách nhiệm nghiệp vụ, có truy vết trở lại phòng. Chi tiết và giới hạn tại `SRS-NATIVE-MEETINGS-v0.1.md`.
