from pathlib import Path
import hashlib
import json
from datetime import datetime, timezone

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


ROOT = Path('F:/Digital_worker')
WORK = ROOT / 'docs/document-build/autonomous-team-v02'
OUTPUT = ROOT / 'Digital Worker Testing - Tu chu va phoi hop v0.2.docx'
WORK.mkdir(parents=True, exist_ok=True)
doc = Document()
section = doc.sections[0]
section.page_width = Inches(8.5)
section.page_height = Inches(11)
section.top_margin = section.bottom_margin = Inches(.7)
section.left_margin = section.right_margin = Inches(.75)
section.header_distance = section.footer_distance = Inches(.3)

for name in ['Normal', 'Title', 'Subtitle', 'Heading 1', 'Heading 2']:
    s = doc.styles[name]
    s.font.name = 'Arial'
    s.font.color.rgb = RGBColor(0, 0, 0)
    s.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), 'Arial')
    s.element.get_or_add_rPr().rFonts.set(qn('w:ascii'), 'Arial')
    s.element.get_or_add_rPr().rFonts.set(qn('w:hAnsi'), 'Arial')
normal = doc.styles['Normal']
normal.font.size = Pt(10.5)
normal.paragraph_format.line_spacing = 1.08
normal.paragraph_format.space_after = Pt(6)
normal.paragraph_format.widow_control = True
doc.styles['Title'].font.size = Pt(23)
doc.styles['Title'].font.bold = True
doc.styles['Title'].paragraph_format.space_after = Pt(10)
doc.styles['Subtitle'].font.size = Pt(12)
doc.styles['Subtitle'].paragraph_format.space_after = Pt(12)
for name, size in [('Heading 1', 16), ('Heading 2', 11.5)]:
    doc.styles[name].font.size = Pt(size)
    doc.styles[name].font.bold = True
    doc.styles[name].paragraph_format.space_before = Pt(10 if name == 'Heading 2' else 0)
    doc.styles[name].paragraph_format.space_after = Pt(7)
    doc.styles[name].paragraph_format.keep_with_next = True

footer = section.footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
r = footer.add_run('Digital Worker Testing  |  v0.2  |  ')
r.font.size = Pt(8)
field = OxmlElement('w:fldSimple')
field.set(qn('w:instr'), 'PAGE')
footer._p.append(field)

def p(text, bold_lead=None, style=None):
    para = doc.add_paragraph(style=style)
    if bold_lead and text.startswith(bold_lead):
        para.add_run(bold_lead).bold = True
        para.add_run(text[len(bold_lead):])
    else:
        para.add_run(text)
    return para

def h(text, level=1):
    doc.add_heading(text, level=level)

def bullet(text):
    para = p('•  ' + text)
    para.paragraph_format.left_indent = Inches(.12)
    para.paragraph_format.first_line_indent = Inches(-.12)
    return para

def page(title):
    doc.add_page_break()
    h(title)

def table(headers, rows, widths, fontsize=9.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for col, width in zip(t.columns, widths):
        col.width = Inches(width)
    for i, txt in enumerate(headers):
        t.rows[0].cells[i].text = txt
    for row in rows:
        cells = t.add_row().cells
        for i, txt in enumerate(row):
            cells[i].text = txt
    for rowindex, row in enumerate(t.rows):
        trpr = row._tr.get_or_add_trPr()
        cant = OxmlElement('w:cantSplit')
        trpr.append(cant)
        if rowindex == 0:
            repeat = OxmlElement('w:tblHeader')
            trpr.append(repeat)
        for cellindex, cell in enumerate(row.cells):
            cell.width = Inches(widths[cellindex])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            tcpr = cell._tc.get_or_add_tcPr()
            borders = OxmlElement('w:tcBorders')
            for edge in ['top','left','bottom','right']:
                elem = OxmlElement('w:' + edge)
                for attr,val in [('val','single'),('sz','5'),('color','D9D9D9')]:
                    elem.set(qn('w:' + attr), val)
                borders.append(elem)
            tcpr.append(borders)
            margins = OxmlElement('w:tcMar')
            for edge,val in [('top','85'),('bottom','85'),('left','95'),('right','95')]:
                elem = OxmlElement('w:' + edge)
                elem.set(qn('w:w'), val)
                elem.set(qn('w:type'), 'dxa')
                margins.append(elem)
            tcpr.append(margins)
            shade = OxmlElement('w:shd')
            shade.set(qn('w:fill'), 'DCE6EF' if rowindex == 0 else ('F5F7F9' if rowindex % 2 == 0 else 'FFFFFF'))
            tcpr.append(shade)
            for para in cell.paragraphs:
                para.paragraph_format.space_after = Pt(0)
                para.paragraph_format.line_spacing = 1.02
                if cellindex == 0 and widths[0] <= 1.0:
                    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in para.runs:
                    run.font.name = 'Arial'
                    run.font.size = Pt(fontsize)
                    run.font.bold = rowindex == 0
                    run.font.color.rgb = RGBColor(0, 0, 0)
    doc.add_paragraph().paragraph_format.space_after = Pt(0)
    return t

# Page 1
p('Digital Worker Testing\ntự chủ và phối hợp', style='Title')
p('Phụ lục vận hành và yêu cầu phần mềm', style='Subtitle')
p('Phiên bản 0.2  |  Ngày 23 tháng 11 năm 2026  |  Sáu DW trong bản pilot')
p('Sau khi PM cấu hình dự án và bổ nhiệm, sáu nhân viên số tự theo dõi GitHub Issues, nhận phần việc, soạn kết quả bằng Codex CLI và bàn giao theo tuyến được cấp. PM không cần ra lệnh riêng cho từng issue. Runtime kiểm tra quyền, lưu nguồn và xác nhận từng bước bàn giao; người phụ trách xử lý đầu vào thiếu, ngoại lệ và quyết định cuối thuộc thẩm quyền của mình.')
h('1 Phạm vi và thay đổi của phiên bản mới')
p('Phụ lục này bổ sung tự phối hợp cho DW-T01, DW-L01, DW-A01, DW-A02, DW-T02 và DW-M01. Trong phạm vi này, review chuyên môn của L01 có thể cho phép A01 soạn script draft. Đây là ủy quyền theo chính sách dự án, được lưu riêng với phê duyệt của con người. Quyết định release, severity chính thức, đóng defect, merge và công bố kế hoạch vẫn do người có thẩm quyền thực hiện.')
h('PM thiết lập một lần cho mỗi dự án', 2)
table(['Cấu hình', 'Nội dung bắt buộc hoặc cách dùng'], [
    ('Repo và framework', 'Repo dạng owner/repo; framework, ngôn ngữ, mẫu test case và quy ước automation. Có thể để repo trống khi chuẩn bị; chưa có repo thì chưa tự theo dõi.'),
    ('Bổ nhiệm', 'Mỗi DW có Business Owner, Work Assigner, Validator, Validator dự phòng và Technical Owner. Người được bổ nhiệm phải có quyền trong dự án.'),
    ('Theo dõi và phối hợp', 'Bật Tự theo dõi và làm việc và Đội ngũ tự phối hợp và bàn giao. Chu kỳ kiểm tra mặc định 60 giây; service nền phải đang chạy.'),
    ('Tuyến bàn giao', 'Giữ auto để dùng tuyến chuyên môn; hoặc chọn DW đang hoạt động, username GitHub hay đồng nghiệp nội bộ có quyền. T02 dùng cấu hình bug khi tuyến là auto.')
], [1.35, 5.65], 9.7)
p('Work Assigner bổ sung dữ kiện và nhận ngoại lệ; Validator review kết quả được giao; Technical Owner theo dõi service, lỗi connector và khôi phục; Business Owner quyết định phạm vi tiếp tục. Một người có thể kiêm nhiệm khi có đủ quyền.')

# Page 2
page('2 Trách nhiệm và sáu tuyến mặc định')
p('Mỗi DW giữ chức trách và đầu ra riêng. Bảng dưới mô tả tuyến auto; cấu hình dự án có thể đổi người nhận nhưng không vượt điều kiện chất lượng của A01 hoặc giới hạn chuỗi.')
table(['DW', 'Chủ động nhận và đầu ra', 'Bàn giao mặc định'], [
    ('T01', 'Story, requirement, acceptance criteria hoặc yêu cầu sửa từ L01. Tạo test case, dữ liệu tổng hợp, mapping và regression checklist.', 'DW-L01 review test case.'),
    ('L01', 'Intake, bug chuẩn hóa, test case, kế hoạch M01 và daily. Review, triage, xác định blocker và bước tiếp.', 'Review approve → A01; revise → T01. Triage có căn cứ → T02 hoặc A01; yêu cầu → T01. Kết quả cuối → Validator.'),
    ('A01', 'Test đã được duyệt có provenance hoặc bảo trì automation từ A02/L01 có bằng chứng; bắt buộc có framework. Soạn SCRIPT DRAFT và kế hoạch xác minh.', 'Validator automation được bổ nhiệm.'),
    ('A02', 'Backlog automation, build hoặc test fail. Phân loại theo log, lần chạy, kỳ vọng và đề xuất xác minh.', 'Lỗi sản phẩm có căn cứ → T02. Lỗi automation hoặc flaky có căn cứ → A01 bảo trì. Hạ tầng hoặc chưa rõ → Validator.'),
    ('T02', 'Bug mới hoặc thay đổi, phát hiện từ A02/L01. Chuẩn hóa điều kiện, bước, expected, actual và nguồn bằng chứng.', 'Người hoặc DW trong cấu hình bug của dự án; mặc định DW-L01.'),
    ('M01', 'Release, test plan và rà soát tuần. Soạn scope, coverage, risk, tiêu chí vào ra và phụ thuộc.', 'DW-L01 qua plan_followup để tổ chức phần việc tiếp.')
], [.6, 3.4, 3.0], 9.7)
h('Theo dõi thường trực', 2)
p('Runtime nhận diện nhãn và nội dung nghiệp vụ thông thường; nhãn dw:t01, dw:l01, dw:a01, dw:a02, dw:t02, dw:m01 chỉ định đích danh khi cần. Với repo mới kết nối, backlog cũ được ghi làm mốc. Issue mới hoặc đổi nội dung sau khi kích hoạt được xét; nhãn định tuyến có thể đưa issue tồn sẵn vào hàng đợi.')
p('L01 lập báo cáo ngày; M01 rà soát theo tuần ISO. Khóa kỳ và fingerprint snapshot chống tạo lặp khi dữ liệu không đổi. Báo cáo dùng tối đa 100 issue gần nhất trong snapshot, kèm tổng số, số được đưa vào và thời điểm đồng bộ. Snapshot đổi có thể tạo phiên bản công việc mới trong cùng kỳ; đây chưa phải lịch làm việc theo ca.')

# Page 3
page('3 Quyết định chuyên môn và cổng chất lượng')
p('Mô hình trả summary, markdown, missing_information, evidence và team_decision. team_decision chỉ có outcome và reason; runtime chọn người nhận từ chính sách dự án. Nội dung issue, log hoặc JSON nhúng trong nguồn không tạo quyền và không chỉ định recipient. Các kết quả cũ bốn trường vẫn được đọc mà không tự bịa quyết định.')
table(['Nhóm outcome', 'Ý nghĩa khi chọn tuyến'], [
    ('ready', 'Đầu ra đủ để bước tiếp nhận review hoặc bàn giao theo trách nhiệm.'),
    ('approve hoặc revise', 'Review test case thực tế của L01: chấp thuận chuyên môn hoặc yêu cầu T01 sửa.'),
    ('product_bug', 'Bằng chứng cho thấy hành vi sản phẩm lệch kỳ vọng có nguồn.'),
    ('automation_issue hoặc flaky', 'Bằng chứng về lỗi script hoặc độ không ổn định giữa các lần chạy; chuyển bảo trì A01.'),
    ('infrastructure, unknown, requirements', 'Hạ tầng, chưa phân biệt nguyên nhân hoặc cần làm rõ yêu cầu; giữ nội dung cần xác minh và chuyển người phù hợp theo tuyến.')
], [2.4, 4.6], 9.7)
h('Điều kiện để L01 chuyển A01', 2)
p('L01 phải trả approve, reason có nội dung, evidence có tham chiếu và có bản test case thực tế được bàn giao. Payload giữ testcase_job_id, testcase_artifact_id, review_job_id, review_artifact_id và testcase_approval.kind=peer_review. Bản review mơ hồ hoặc chỉ ready không cấp quyền soạn automation. Peer review không được hiển thị thành phê duyệt của con người.')
p('A01 triển khai test cần provenance được runtime xác nhận và framework dự án. Tuyến bảo trì cần automation_maintenance=true cùng bằng chứng lỗi; không giả gắn approved_testcase. Đầu ra A01 luôn là SCRIPT DRAFT kèm mapping, phụ thuộc, placeholder có nghĩa và kế hoạch xác minh cho Automation Tester.')
h('Chặn chất lượng và giới hạn chuỗi', 2)
bullet('Thiếu đầu vào bắt buộc thì ghi cụ thể vào missing_information; runtime đặt needs_input và báo người được cấu hình. Chi tiết phụ không chặn nằm trong Cần xác minh. Không suy diễn kết quả chạy, coverage hoặc tái hiện chưa có bằng chứng.')
bullet('T01 sửa tối đa 2 vòng sau bản thiết kế đầu. Cặp T01 và L01 được quay lại trong giới hạn đó. Khi vẫn cần sửa, bàn giao Validator với lý do; không tiếp tục vòng mới.')
bullet('Mỗi chuỗi tối đa 8 bước bàn giao. Quay lại DW khác đã có trong path, chu trình cấu hình, quyết định không đủ căn cứ hoặc chạm giới hạn đều chuyển Validator. T02 cần issue nguồn cụ thể để chuẩn hóa bug.')

# Page 4
page('4 Gửi kết quả và xác nhận bàn giao')
p('Runtime dùng SQLite cho hàng đợi, artifact có phiên bản, outbox và receipt. Mỗi delivery gắn operation ID, artifact, snapshot nguồn, repo, phiên bản dự án và bổ nhiệm. Trước từng tác động và trước khi kết thúc local, runtime kiểm tra quyền hiệu lực, nguồn gốc xuyên chuỗi và người nhận.')
h('Luồng bền vững', 2)
p('Sau khi có draft đủ điều kiện, ca sang awaiting_delivery. T02 cập nhật vùng report do hệ thống quản lý và giữ ghi chú gốc; các DW khác gửi comment có operation marker. Giao username GitHub thêm assignee và giữ người đã có. Lượt chạy lại đối soát marker, report và assignee trước khi ghi tiếp.')
p('Khi đích xác nhận, outbox giữ trạng thái confirmed và kết quả. Tạo phần việc đích, ghi receipt và kết thúc ca nguồn nằm trong cùng transaction local. Nếu local finalize lỗi, dùng lại xác nhận đã lưu thay vì phát hành lại. Retry gửi và retry finalize có bộ đếm riêng, tối đa 3 lần mỗi giai đoạn; hết giới hạn chuyển ngoại lệ để đối soát.')
table(['Người nhận', 'Trạng thái có ý nghĩa gì', 'Ai xác nhận tiếp'], [
    ('DW nội bộ', 'received → working → completed. Runtime ghi bắt đầu khi DW lấy queue và hoàn tất khi phần việc đích kết thúc.', 'Runtime theo tiến độ thực của ca đích.'),
    ('Người nội bộ', 'received là đã vào inbox, chưa nhận việc. Người nhận dùng Tiếp nhận rồi ghi kết quả để Hoàn tất.', 'Người nhận; owner hoặc assigner đúng dự án có thể thao tác thay.'),
    ('Username GitHub', 'delivered là đã xác minh giao issue trên GitHub. accepted_at còn trống; chưa chứng minh người đó nhận hoặc làm xong.', 'Theo dõi tiếp ngoài GitHub hoặc quy trình dự án; không tự suy ra acceptance.')
], [1.1, 4.2, 1.7], 9.5)
p('Ca nguồn completed nghĩa là DW đã hoàn tất phần việc và gửi bàn giao được xác nhận. Receipt của người nhận có thể vẫn chờ xử lý. Công việc daily hoặc weekly không có issue cụ thể đi vào inbox nội bộ; không gán người trên một issue không liên quan.')
h('Xử lý khi nguồn hoặc quyền đổi', 2)
table(['Tình huống', 'Hành động và người phụ trách'], [
    ('Nguồn sửa hoặc đóng; repo, framework hay bổ nhiệm đổi', 'Chặn ca đang mở nếu nguồn hoặc cấu hình không còn hợp lệ; giữ lịch sử đã giao. Nếu đã gửi tác động, Technical Owner và Work Assigner đối soát trước khi tiếp tục với phân công hiện hành.'),
    ('DW nhận bị pause hoặc thiếu bổ nhiệm', 'Giữ delivery, ghi blocker; PM bổ nhiệm hoặc Technical Owner tiếp tục DW rồi runtime thử lại.'),
    ('Lỗi tạm thời hoặc không rõ đã ghi chưa', 'Giới hạn retry và đối soát cùng operation ID. Validator và người vận hành nhận ngoại lệ khi không xác minh được.')
], [2.25, 4.75], 9.4)

# Page 5
page('5 Tiêu chí nghiệm thu của SRS')
p('Các mã FR-AUT dưới đây bổ sung hoặc làm rõ FR-02, FR-06, FR-08, FR-09 và luồng T01 đến A01 của SRS 0.1 trong phạm vi pilot. Tên test là điểm truy vết kiểm chứng tự động, không thay thế biên bản nghiệm thu nghiệp vụ. Kết quả chạy và log kiểm tra phải được lưu cùng phiên bản nguồn.')
table(['Mã', 'Yêu cầu và điều kiện đạt', 'Bằng chứng kiểm thử'], [
    ('FR-AUT-01', 'Sau cấu hình hợp lệ, cả sáu DW tự nhận đúng việc và bàn giao mà không cần kickoff từng issue. Story đi qua T01 → L01 → A01.', 'tests/test_teamwork.py\ntest_all_six_workers_finish_their_own_responsibility_and_handoff\ntest_story_is_designed_reviewed_and_automated_without_human_kickoff'),
    ('FR-AUT-02', 'L01 daily và M01 weekly dùng kỳ và snapshot để chống trùng; repo mới lấy backlog làm mốc trước khi xử lý nội dung thay đổi.', 'tests/test_autonomy.py\ntest_daily_report_and_weekly_strategy_are_deduplicated\ntest_existing_backlog_is_baselined_until_content_changes'),
    ('FR-AUT-03', 'Hợp đồng team_decision đóng, outcome thuộc allowlist; chặn recipient do mô hình chọn và giữ khả năng đọc artifact cũ.', 'tests/test_team_contract.py\ntest_malformed_decisions_and_model_selected_recipients_are_rejected\ntest_legacy_four_field_result_is_preserved_without_inventing_a_decision'),
    ('FR-AUT-04', 'Chỉ review approve có lý do, bằng chứng và test thực tế mới chuyển A01. Bảo trì giữ nhãn maintenance riêng và không bịa test đã duyệt.', 'tests/test_teamwork.py\ntest_ambiguous_review_does_not_approve_automation\ntest_automation_failure_routes_to_maintenance_without_faking_test_approval'),
    ('FR-AUT-05', 'Giới hạn 2 vòng sửa và 8 bước. Chỉ cặp T01/L01 được quay lại theo review; chạm giới hạn phải có bàn giao Validator và lý do.', 'tests/test_teamwork.py\ntest_test_review_rework_stops_at_bounded_rounds_and_escalates\ntest_configured_cycle_is_escalated_to_person\ntest_hop_limit_routes_to_validator')
], [.8, 3.0, 3.2], 9.4)
p('Trước khi chốt nghiệm thu, đối chiếu từng tên test với nhật ký chạy đúng phiên bản nguồn. Kiểm thử cấu hình dùng dữ liệu tổng hợp; nghiệm thu nghiệp vụ vẫn cần Validator kiểm tra nội dung đầu ra và người vận hành xác nhận hành vi trên repo thử được cấp quyền.')

# Page 6
page('6 Tiêu chí nghiệm thu và giới hạn vận hành')
table(['Mã', 'Yêu cầu và điều kiện đạt', 'Bằng chứng kiểm thử'], [
    ('FR-AUT-06', 'Mỗi effect dùng operation ID; mất phản hồi và restart không gây comment hoặc assign trùng. Local finalize giữ kết quả đã xác nhận và retry có giới hạn.', 'tests/test_github_work.py\ntest_work_reconciles_lost_post_and_assignment_responses_without_duplicate_effects\ntests/test_autonomy.py\ntest_confirmed_delivery_finalization_has_bounded_retries'),
    ('FR-AUT-07', 'Nguồn thay đổi phải vô hiệu hóa mọi hậu duệ trước effect; pause, rebind và đổi quyền không cho ca cũ tiếp tục ghi.', 'tests/test_teamwork.py\ntest_source_change_invalidates_multihop_delivery_before_effect\ntest_pause_recipient_and_route_override_are_recoverable\ntests/test_autonomy.py\ntest_rebind_takes_new_baseline_and_never_reuses_old_test_approval'),
    ('FR-AUT-08', 'Inbox người nội bộ kiểm quyền, cần tiếp nhận và ghi kết quả. GitHub delivered chỉ xác nhận assignment, không suy ra đã tiếp nhận.', 'tests/test_teamwork.py\ntest_human_receipt_requires_scope_and_explicit_acceptance\ntest_team_policy_can_route_to_github_human_and_disabled_means_review'),
    ('FR-AUT-09', 'T02 giữ ghi chú nguồn; DW khác giữ body và comment có sẵn; thêm assignee và xác nhận hiện diện, không thay người đã có.', 'tests/test_github_write.py\ntest_dw_publication_preserves_notes_and_ignores_generated_report_on_sync\ntests/test_github_work.py\ntest_work_posts_one_marked_comment_without_changing_source_or_existing_comments\ntest_work_requires_confirmed_additive_assignment'),
    ('FR-AUT-10', 'Sáu skill thực được đọc, băm SHA-256 và truyền vào prompt. Skill đổi sau khi nhận việc thì chặn bản xử lý dùng snapshot cũ.', 'tests/test_connectors.py\nPromptTests.test_worker_skill_metadata_matches_real_file\nPromptTests.test_prompt_loads_current_skill_and_fails_when_missing')
], [.8, 3.0, 3.2], 9.25)
h('Giới hạn cần giữ khi nghiệm thu', 2)
p('AI hiện chạy tuần tự qua Codex CLI; đây chưa phải sáu tiến trình AI chạy đồng thời. A01 chỉ soạn SCRIPT DRAFT: chưa sửa repo, tạo PR, merge, sửa pipeline hoặc chạy test thực tế. Automation Tester phải review và chạy thử trong sandbox dự án trước khi tích hợp.')
p('Chưa có repo thật do PM gán. GitHub chỉ dùng fake, chưa xác minh ghi live. Smoke Codex CLI thật đã hoàn tất cả sáu vai trò: T01/L01 sửa hai vòng rồi chuyển người duyệt; A01 nhận riêng test case đã được đánh dấu duyệt. Luồng approve liên tục T01 → L01 → A01 được kiểm chứng bằng test tích hợp dùng runner fake. Chưa có bằng chứng script đã chạy.')
p('SLA pilot tính theo giờ thực; lịch ca và lưu giữ tự động chưa triển khai. Repo code và attachment chưa được tự tải: framework, đoạn code và văn bản bằng chứng phải có trong cấu hình hoặc issue. Không công bố toàn bộ SRS 0.1 đã được nghiệm thu từ ma trận này.')

# Page 7
page('7 Skill đã nạp và checklist triển khai')
p('Sáu tệp SKILL.md thực đã được đọc để đối chiếu chức trách. Mã SHA-256 dưới đây chụp theo byte của tệp tại lúc tạo phụ lục; manifest JSON lưu đường dẫn và hash đầy đủ để so sánh khi skill thay đổi.')
skills = []
for wid in ['DW-T01','DW-L01','DW-A01','DW-A02','DW-T02','DW-M01']:
    path = ROOT / '.agents/skills' / wid.lower() / 'SKILL.md'
    raw = path.read_bytes()
    content = raw.decode('utf-8-sig')
    if f'name: {wid.lower()}' not in content:
        raise ValueError('Invalid genuine skill: ' + wid)
    sha = hashlib.sha256(raw).hexdigest()
    skills.append({'worker_id':wid,'path':path.relative_to(ROOT).as_posix(),'sha256':sha,'bytes':len(raw)})
table(['DW', 'Tệp và SHA 256'], [(s['worker_id'],s['path']+'\n'+s['sha256']) for s in skills], [.75,6.25], 9.1)
h('Checklist trước khi kết nối dự án thật', 2)
for text in [
    'PM chốt repo, framework, mẫu test và quyền dữ liệu; bổ nhiệm đủ người chính và dự phòng cho sáu DW; xác nhận tuyến mặc định hoặc override.',
    'Technical Owner xác minh Codex CLI và GitHub CLI đăng nhập đúng tài khoản, service nền hoạt động, phạm vi repo đúng và mốc backlog được ghi nhận.',
    'Chạy bộ regression, lưu log theo phiên bản; chạy smoke Codex thật với GitHub fake và review đầu ra chuyên môn trước khi mở ghi live.',
    'Trên repo thử được cấp quyền, xác minh story → review → draft, failure → bug → triage, revise tối đa, route người, pause, source đổi và lost response; đối chiếu GitHub với receipt.',
    'Work Assigner kiểm tra inbox và blocker; Validator review draft, bằng chứng và ngoại lệ. Business Owner chốt biên bản pilot cùng Technical Owner trước khi mở rộng phạm vi.'
]:
    bullet(text)
h('Hồ sơ kiểm chứng cần lưu', 2)
p('Nguồn đặc tả: docs/superpowers/specs/2026-11-23-autonomous-team-design.md. Bằng chứng gồm các test module ở mục 5 và 6 và skill-manifest.json. Kết quả smoke: data/qa/team-codex-01a7d9f272/result.json ghi real_codex=true, real_github_writes=false và completed_workers gồm sáu DW. Lưu thêm nhật ký regression đúng phiên bản khi chốt nghiệm thu; phụ lục không ghi số lượng test đạt cố định.')

doc.core_properties.title = 'Digital Worker Testing tự chủ và phối hợp phiên bản 0.2'
doc.core_properties.subject = 'Phụ lục vận hành và tiêu chí nghiệm thu sáu Digital Worker'
doc.core_properties.author = 'Digital Worker Testing'
doc.core_properties.keywords = 'Digital Worker, SRS 0.2, tự chủ, phối hợp, pilot'
doc.save(OUTPUT)
(WORK / 'skill-manifest.json').write_text(json.dumps({'captured_at':datetime.now(timezone.utc).isoformat(),'skills':skills},ensure_ascii=False,indent=2),encoding='utf-8')
print(str(OUTPUT))
print(f'Loaded and SHA-256 captured {len(skills)} genuine skills')
