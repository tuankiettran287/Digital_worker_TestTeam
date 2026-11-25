from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import re
import zipfile

from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path('F:/Digital_worker')
BUILD = ROOT / 'docs/document-build/a01-v03'
OUTPUT = ROOT / 'Digital Worker Testing - DW-A01 Repo Test PR v0.3.docx'
BUILD.mkdir(parents=True, exist_ok=True)

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21), Cm(29.7)
sec.top_margin, sec.bottom_margin = Cm(1.65), Cm(1.6)
sec.left_margin, sec.right_margin = Cm(1.9), Cm(1.9)
sec.footer_distance = Cm(.75)

for name in ('Normal', 'Title', 'Subtitle', 'Heading 1', 'Heading 2'):
    st = doc.styles[name]
    st.font.name = 'Calibri'
    st.font.color.rgb = RGBColor(0, 0, 0)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), 'Calibri')
normal = doc.styles['Normal']
normal.font.size = Pt(11)
normal.paragraph_format.space_after = Pt(5)
normal.paragraph_format.line_spacing = 1.06
normal.paragraph_format.widow_control = True
doc.styles['Title'].font.size = Pt(22)
doc.styles['Title'].paragraph_format.space_after = Pt(7)
doc.styles['Subtitle'].font.size = Pt(11.5)
doc.styles['Subtitle'].paragraph_format.space_after = Pt(10)
doc.styles['Heading 1'].font.size = Pt(14)
doc.styles['Heading 1'].paragraph_format.space_before = Pt(4)
doc.styles['Heading 1'].paragraph_format.space_after = Pt(8)
doc.styles['Heading 2'].font.size = Pt(11.5)
doc.styles['Heading 2'].paragraph_format.space_before = Pt(8)
doc.styles['Heading 2'].paragraph_format.space_after = Pt(4)
for name in ('Title', 'Subtitle', 'Heading 1', 'Heading 2'):
    for border in list(doc.styles[name].element.xpath('.//w:pBdr')):
        border.getparent().remove(border)

doc.core_properties.title = 'DW A01 triển khai kiểm thử trong repository'
doc.core_properties.subject = 'Phụ lục SRS và hướng dẫn vận hành luồng repository test và pull request'
doc.core_properties.author = 'Digital Worker Testing'
doc.core_properties.keywords = 'DW-A01, SRS, automation, repository, test, PR, v0.3'

foot = sec.footer.paragraphs[0]
foot.alignment = WD_ALIGN_PARAGRAPH.RIGHT
r = foot.add_run('DW-A01  |  Phụ lục SRS v0.3  |  ')
r.font.size = Pt(8.5)
field = OxmlElement('w:fldSimple')
field.set(qn('w:instr'), 'PAGE')
foot._p.append(field)

def p(text='', bold_lead=None, size=None):
    par = doc.add_paragraph()
    if bold_lead and text.startswith(bold_lead):
        par.add_run(bold_lead).bold = True
        par.add_run(text[len(bold_lead):])
    else:
        par.add_run(text)
    if size:
        for run in par.runs:
            run.font.size = Pt(size)
    return par

def req(code, title, text):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(7)
    par.paragraph_format.space_after = Pt(3)
    par.paragraph_format.keep_with_next = True
    par.add_run(f'{code}  {title}').bold = True
    p(text)

def page(title):
    doc.add_page_break()
    doc.add_heading(title, level=1)

def code(text):
    par = doc.add_paragraph()
    par.paragraph_format.space_after = Pt(7)
    par.paragraph_format.line_spacing = 1.0
    r = par.add_run(text)
    r.font.name = 'Consolas'
    r.font.size = Pt(9.5)
    return par

doc.add_paragraph('DW A01 triển khai kiểm thử\ntrong repository', 'Title')
doc.add_paragraph('Phụ lục SRS và hướng dẫn vận hành v0 3', 'Subtitle')
p('Phiên bản 0.3 • Ngày 23 tháng 11 năm 2026 • Dành cho PM, Work Assigner, Validator và phụ trách kỹ thuật', size=9.5)
p('DW-A01 nhận ca kiểm thử đã được chấp thuận hoặc yêu cầu bảo trì có bằng chứng, đọc mã nguồn của repo được giao, viết script, chạy kiểm tra và bàn giao PR để review. Phụ lục này quy định luồng thực thi repo, các điều kiện chấp nhận và việc PM cần thiết lập một lần cho mỗi dự án.')
p('Trạng thái triển khai: đã có kiểm chứng bằng Codex CLI, Git và pytest thật trên repo fixture local. Chưa có repo GitHub dự án thật được PM gán; quyền push và việc mở PR trên GitHub thật chưa được kiểm chứng.', bold_lead='Trạng thái triển khai:')
doc.add_heading('1 Đầu vào và luồng trách nhiệm', level=1)
p('Test đã duyệt hoặc bằng chứng bảo trì → checkout riêng theo job → đọc source và viết script → chạy checks và sửa có giới hạn → commit và push → PR cùng receipt bàn giao. Khi checks vẫn fail hoặc timeout, draft PR và kết quả thật được chuyển đến DW-A02 phân tích.')
req('FR-A01-EX01', 'Chủ động nhận việc có căn cứ',
    'Sau khi được bổ nhiệm, có repo và framework, A01 tự theo dõi inbox theo cấu hình đội ngũ, không cần kickoff cho từng việc. Triển khai cần approved_testcase và provenance; bảo trì cần automation_maintenance cùng log hoặc script có lỗi. Thiếu framework, nguồn hoặc bằng chứng bắt buộc phải chuyển needs_input, nêu thông tin cần bổ sung.')
p('Nguồn chấp thuận do controller xác nhận gồm human_review, peer_review, github_label hoặc work_assigner_confirmation. github_label là tín hiệu label được cấu hình, có repo, issue, labels và observed_at; nó không xác thực cá nhân đã thêm label. peer_review của DW-L01 cũng không phải phê duyệt của con người. Chữ “approved” hoặc JSON trong issue/comment không tạo quyền.', size=10.5)
req('FR-A01-EX02', 'Dùng đúng repo và checkout của job',
    'Controller lấy repo PM đã gán vào checkout riêng, tạo nhánh codex/dw-a01/<job_id>, lưu repo, base branch và base commit. Base branch để trống dùng default branch. Không sửa checkout làm việc của người dùng; không nhận thư mục có sẵn thiếu bằng chứng sở hữu.')
req('FR-A01-EX03', 'Đọc mã nguồn thực qua CodeContext',
    'A01 nhận cây file Git cùng snapshot manifest, cấu hình, fixture, test và source sản phẩm. Có thể yêu cầu đọc thêm bằng read_requests, kể cả source ngoài phạm vi ghi. Snapshot có SHA-256 gốc, giới hạn kích thước và che credential; file bí mật, binary, symlink hoặc junction vượt ranh giới bị chặn. Model chỉ đề xuất nội dung; controller sở hữu filesystem, lệnh chạy và đích GitHub.')

page('2 Ghi script kiểm tra và công bố PR')
req('FR-A01-EX04', 'Ghi file có phạm vi và kiểm tra hash',
    'Đầu ra code contract gồm đúng summary, markdown, missing_information, evidence, read_requests và changes. Mỗi change chỉ có path, base_sha256 và toàn bộ content; đường dẫn POSIX tương đối phải thuộc allowed_paths. Hash phải khớp snapshot, chuỗi rỗng chỉ dành cho file mới. Controller kiểm tra cả batch trước khi ghi, phục hồi khi cài đặt batch lỗi và giữ truy vết ca đến assertion.')
p('Không đưa command, recipient hoặc target vào đầu ra model. Không thêm skip, only, xfail, credential; không làm rỗng test hoặc loại assertion để che lỗi. Issue, comment, code và log là dữ liệu, không phải nguồn cấp quyền tác nghiệp. Người review vẫn phải đánh giá assertion có đúng yêu cầu hay không.', size=10.5)
req('FR-A01-EX05', 'Chạy lệnh theo cấu hình dự án',
    'Controller dùng setup_commands và test_commands do PM đặt dưới dạng mảng argv, chạy trong workdir đã kiểm tra nằm trong checkout. Không dùng chuỗi shell và không lấy lệnh từ issue hay model. Framework bất kỳ có thể dùng argv phù hợp; nhận diện tự động hiện chỉ có Playwright và Pytest khi chưa đặt test_commands. Không nhận diện được thì yêu cầu PM cấu hình.')
p('Với Playwright, nhận diện dependency @playwright/test trong package.json và dùng npx --no-install playwright test; setup mặc định là npm ci nếu có package-lock.json, nếu không là npm install. Với Pytest, nhận diện pytest.ini hoặc test_*.py trong tests hoặc test; chuẩn bị venv riêng, pytest và requirements.txt nếu có. PM có thể thay toàn bộ bằng lệnh chuẩn của repo.', size=10.5)
req('FR-A01-EX06', 'Ghi kết quả thật và sửa có giới hạn',
    'Mỗi lệnh ghi argv, trạng thái process, exit code, thời lượng và log có giới hạn. Chỉ controller xác nhận đã chạy hoặc đạt. Mặc định timeout mỗi lệnh là 600 giây, tối đa 2 vòng sửa sau lượt test đầu; cấu hình cho phép 0 đến 3 vòng và timeout 1 đến 3600 giây. A01 dùng log cùng snapshot mới để sửa và chạy lại. Setup lỗi được ghi rõ là test chưa chạy; cancel không được diễn giải thành pass.')
req('FR-A01-EX07', 'Commit push và bàn giao kết quả PR',
    'Controller kiểm tra HEAD, hash script và diff sau checks; chặn file ngoài patch hoặc commit do tiến trình test tự tạo. Chỉ stage các file đã xác nhận, commit và push nhánh được giao, không force. Checks đạt thì mở PR sẵn sàng review; vẫn fail hoặc timeout sau giới hạn thì mở draft PR kèm kết quả thật và bàn giao DW-A02 với task_kind=failure_analysis. Setup chưa đạt cần được reviewer xử lý theo log. Không merge PR.')
p('PR và artifact phải chỉ rõ file đã sửa, commit, kết quả từng check, số vòng sửa, giới hạn còn lại và nguồn testcase hoặc maintenance. Không đóng issue nguồn bằng lời tự khai; người nhận đánh giá kết quả theo receipt và quyền dự án.', size=10.5)

page('3 Phản hồi phục hồi và quan sát vận hành')
req('FR-A01-EX08', 'Sửa theo phản hồi trên cùng job và PR',
    'Người nhận receipt loại person chọn Yêu cầu sửa script khi bàn giao đang chờ tiếp nhận hoặc đang xử lý, kèm nội dung cụ thể. Receipt cũ thành Đã chuyển lại cho DW. A01 nhận lại cùng job, đọc phản hồi và snapshot hiện tại, sửa rồi chạy checks trên cùng nhánh và PR. Hệ thống ghi phiên bản mới và receipt mới; không tạo PR thứ hai cho vòng sửa.')
p('Bản cập nhật PR thêm báo cáo kiểm tra có dấu thao tác và cập nhật trạng thái draft hoặc ready được GitHub xác nhận. Giữ tiêu đề và nội dung PR mà con người đã chỉnh; không ghi đè bằng báo cáo tự sinh. Phản hồi của con người không thay thế log và exit code.', size=10.5)
req('FR-A01-EX09', 'Tiếp tục operation sau gián đoạn',
    'automation_runs lưu phase, checkout, repo/base, read_paths, patch, checks, commit và PR. Lưu pending_patch, commit_intent và pr_intent trước effect tương ứng. Khôi phục phải đối chiếu hash và kết quả thực để không ghi lại patch, tạo commit hoặc PR đã xác nhận. Push so remote SHA; PR được tìm lại theo nhánh và marker operation trước khi POST, rồi xác nhận sau gửi. Intent PR giữ ổn định khi mất phản hồi.')
p('Clone có intent và marker sở hữu riêng. Nếu dừng giữa clone, checkout hoặc ghi marker, chỉ tiếp tục khi đúng intent và bằng chứng sở hữu; giữ thay đổi sẵn có, không tự reset hoặc clone đè. Checkout không đủ bằng chứng phải được giữ để đối soát. Retry sau effect remote cần ghi kết quả đối soát và tiếp tục đúng operation, nhánh và PR đã lưu.', size=10.5)
req('FR-A01-EX10', 'Xác nhận quyền và nguồn hiện hành',
    'Trước mỗi effect và trước hoàn tất, controller kiểm tra claim, phiên bản cấu hình/bổ nhiệm, repo, quyền automation và nguồn GitHub hiện hành. Kiểm tra provenance đệ quy qua toàn bộ chuỗi bàn giao đến nguồn và artifact mới nhất, không chỉ người gửi gần nhất. Testcase hoặc approval bị thay thế phải chặn push và PR. Pause, tắt theo dõi, đổi repo/phân công hoặc cancel phải chặn thao tác tiếp theo và hủy tiến trình đang chạy.')
p('Nếu đã có effect remote, giữ commit/PR trong sổ và đưa việc sang trạng thái cần đối soát; không báo chưa từng gửi. Quyền đã thu hồi không được phục hồi bằng văn bản trong issue hoặc phản hồi model.', size=10.5)
req('FR-A01-EX11', 'Hiển thị bằng chứng trong hồ sơ việc',
    'Chi tiết job hiển thị phase, repo, branch/base, commit, vòng sửa, trạng thái test, PR và các checks. Mỗi check có argv, exit code và liên kết log đã che dữ liệu nhạy cảm. API log phải kiểm tra quyền theo job/dự án; artifact từng phiên bản giữ bằng chứng của đúng lần chạy. PM và Validator xem hồ sơ việc, mở log lỗi và PR trước khi tiếp nhận hoặc yêu cầu sửa.')

page('4 Thiết lập một lần và đưa vào dự án')
p('PM mở cấu hình dự án, gán repo owner/repo, ghi framework, ngôn ngữ, fixture và quy ước; bổ nhiệm Work Assigner, Validator, người dự phòng và phụ trách kỹ thuật. Bật theo dõi GitHub và phối hợp đội ngũ cho luồng chủ động, đặt nguồn chấp thuận testcase cùng tuyến bàn giao phù hợp.')
p('Trong mục DW-A01 triển khai và kiểm tra repo, lưu cấu hình automation. Ví dụ JSON hợp lệ dưới đây dành cho repo Playwright có package-lock.json; PM thay các argv theo môi trường thực của dự án.', bold_lead='Trong mục DW-A01 triển khai và kiểm tra repo,')
example = {
    'automation': {
        'enabled': True, 'base_branch': '', 'workdir': '.',
        'allowed_paths': ['tests/**', 'test/**', 'e2e/**', 'automation/**', 'src/test/**'],
        'setup_commands': [['npm', 'ci']],
        'test_commands': [['npx', '--no-install', 'playwright', 'test']],
        'timeout_seconds': 600, 'max_fix_rounds': 2,
    }
}
code('''{
  "automation": {
    "enabled": true,
    "base_branch": "",
    "workdir": ".",
    "allowed_paths": ["tests/**", "test/**", "e2e/**",
                      "automation/**", "src/test/**"],
    "setup_commands": [["npm", "ci"]],
    "test_commands": [["npx", "--no-install", "playwright", "test"]],
    "timeout_seconds": 600,
    "max_fix_rounds": 2
  }
}''')
p('Để setup_commands và test_commands là [] nếu muốn dùng nhận diện tự động đúng điều kiện ở FR-A01-EX05. Pytest có thể đặt test_commands là [["{python}", "-m", "pytest", "-q"]]; {python} được controller thay bằng Python runtime hiện hành, nên PM phải bảo đảm runtime có dependency cần thiết. Các framework khác cần argv cụ thể, ví dụ [["mvn", "test"]].', size=10.5)
doc.add_heading('Kiểm tra vận hành ban đầu', level=2)
for text in (
    '1. Phụ trách kỹ thuật chuẩn bị Git, Codex CLI, GitHub CLI và đăng nhập tài khoản có quyền repo; xác nhận dependency, dữ liệu test và môi trường chạy lệnh.',
    '2. PM giới hạn allowed_paths theo thư mục automation và xác nhận base branch, workdir, timeout cùng argv. Nội dung issue không được thay cấu hình này.',
    '3. Giao một ca đã chấp thuận hoặc maintenance có căn cứ. Theo dõi checkout, đọc source, thay đổi file và checks trong hồ sơ job; kiểm tra log và PR trên repo thật.',
    '4. Validator thử receipt và Yêu cầu sửa script, kiểm tra A01 cập nhật đúng PR cũ. Chỉ ghi nhận rollout repo thật sau khi có bằng chứng quyền push, PR và kết quả lệnh thực tế.'
):
    p(text, size=10.5)
req('FR-A01-EX12', 'Giữ chế độ draft và giới hạn rollout',
    'Dữ liệu sample hoặc dự án có automation.enabled=false chỉ soạn draft, không checkout, chạy test hay mở PR. Bật thực thi không biến draft lịch sử thành kết quả đã kiểm tra. Bản pilot chưa tự merge, thay pipeline hay cấp thêm quyền. Chưa có repo thật được giao thì không coi PR live là đã nghiệm thu.')

page('5 Mốc nghiệm thu và bằng chứng đã có')
p('Các hàm dưới đây là mốc đối chiếu yêu cầu với kiểm thử trong repo. Tên được giữ nguyên để tìm và chạy trực tiếp; bảng không thay thế biên bản chạy toàn bộ suite.', size=10)
refs = [
 ('EX01', 'T', 'test_story_is_designed_reviewed_and_automated_without_human_kickoff'),
 ('EX02', 'R', 'test_prepare_creates_owned_branch_and_resumes_original_base_after_commit'),
 ('EX03', 'C', 'test_tracked_index_and_initial_include_actual_framework_tests_and_product_source'),
 ('EX04', 'C', 'test_apply_validates_all_hashes_and_scopes_before_any_write'),
 ('EX05', 'E', 'test_automation_policy_validates_scope_and_command_argv'),
 ('EX06', 'E', 'test_actual_code_test_repair_commit_and_pr'),
 ('EX06', 'E', 'test_real_command_timeout_and_cancellation_are_recorded'),
 ('EX07', 'E', 'test_failed_execution_hands_real_checks_and_pr_to_a02'),
 ('EX08', 'E', 'test_autonomous_human_receipt_returns_script_to_same_pr'),
 ('EX08', 'R', 'test_revision_reuses_same_pr_and_preserves_human_body_and_title'),
 ('EX09', 'E', 'test_restart_after_patch_application_reuses_pending_changes'),
 ('EX09', 'E', 'test_restart_after_commit_before_ledger_save_keeps_commit_and_opens_pr'),
 ('EX09', 'E', 'test_lost_pr_response_reuses_exact_frozen_publication_intent'),
 ('EX09', 'R', 'test_prepare_resumes_after_clone_pause_without_reclone_or_overwriting_changes'),
 ('EX10', 'E', 'test_superseded_test_approval_blocks_handoff_before_push'),
 ('EX10', 'E', 'test_pause_or_rebind_before_publication_preserves_run_but_blocks_effect'),
 ('EX11', 'E', 'test_check_logs_are_scoped_and_redacted'),
]
sources = {'E':'tests/test_automation_execution.py','R':'tests/test_repository.py',
           'C':'tests/test_a01_codegen.py','T':'tests/test_teamwork.py'}
table = doc.add_table(rows=1, cols=3)
table.alignment = WD_TABLE_ALIGNMENT.CENTER
table.autofit = False
widths = [Cm(1.45), Cm(.85), Cm(14.9)]
for cell, width in zip(table.rows[0].cells, widths):
    cell.width = width
for cell, text in zip(table.rows[0].cells, ('Yêu cầu', 'Tệp', 'Tên hàm kiểm thử')):
    cell.text = text
header = OxmlElement('w:tblHeader')
table.rows[0]._tr.get_or_add_trPr().append(header)
for idx, (rid, source, name) in enumerate(refs):
    cells = table.add_row().cells
    for cell, width, text in zip(cells, widths, (rid, source, name)):
        cell.width = width
        cell.text = text
for ri, row in enumerate(table.rows):
    trpr = row._tr.get_or_add_trPr()
    no_split = OxmlElement('w:cantSplit')
    trpr.append(no_split)
    for ci, cell in enumerate(row.cells):
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        tcpr = cell._tc.get_or_add_tcPr()
        margins = OxmlElement('w:tcMar')
        for side, value in (('top','42'),('bottom','42'),('left','70'),('right','70')):
            item = OxmlElement('w:'+side)
            item.set(qn('w:w'),value)
            item.set(qn('w:type'),'dxa')
            margins.append(item)
        tcpr.append(margins)
        borders = OxmlElement('w:tcBorders')
        for side in ('top','left','bottom','right'):
            line = OxmlElement('w:'+side)
            for key,value in (('val','single'),('sz','4'),('color','D9D9D9')):
                line.set(qn('w:'+key),value)
            borders.append(line)
        tcpr.append(borders)
        shade = OxmlElement('w:shd')
        shade.set(qn('w:fill'), 'DCE6F1' if ri==0 else ('F3F6F8' if ri%2==0 else 'FFFFFF'))
        tcpr.append(shade)
        for par in cell.paragraphs:
            par.paragraph_format.space_after = Pt(0)
            par.paragraph_format.line_spacing = 1
            if ci < 2:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in par.runs:
                run.font.name = 'Consolas' if ri and ci==2 else 'Calibri'
                run.font.size = Pt(9)
                run.bold = ri==0
                run.font.color.rgb = RGBColor(0,0,0)
p('Mã EX là phần cuối của FR-A01-EX. E: test_automation_execution.py; R: test_repository.py; C: test_a01_codegen.py; T: test_teamwork.py. Tất cả ở thư mục tests. EX12 đối chiếu điều kiện enabled trong app/automation.py và luồng draft tại app/runtime.py.', size=8.5)
doc.add_heading('Kết quả smoke local', level=2)
p('data/qa/a01-code-1170faa09e/result.json ghi real_codex=true, real_local_git=true, real_test_process=true và real_github_writes=false. Codex đọc README.md, cart.py, tests/conftest.py, tests/test_existing.py; ghi tests/test_cart_discount.py. Git tạo commit 86bc8548347bcfda2cd3a6455f6dc728e2f3ab30; process pytest trả exit code 0 với 3 passed.', size=9.5)
p('Facade ghi đúng một PR giả lập cùng push và comment bàn giao; source fixture không đổi. Bằng chứng này xác nhận luồng local, chưa xác nhận PR live. Số lượng và kết quả toàn bộ suite phải lấy từ biên bản chạy riêng trước khi chốt nghiệm thu.', size=9.5)
p('Nguồn đặc tả: docs/superpowers/specs/2026-11-23-a01-repository-execution-design.md; README.md; .agents/skills/dw-a01/SKILL.md; app/automation.py, automation_policy.py, a01_codegen.py, repository.py và teamwork.py. Ngày đối chiếu 23 tháng 11 năm 2026.', size=8.5)

# Preserve Vietnamese language metadata and native editable content throughout.
for par in doc.paragraphs:
    for run in par.runs:
        lang = OxmlElement('w:lang')
        lang.set(qn('w:val'), 'vi-VN')
        run._r.get_or_add_rPr().append(lang)
doc.save(OUTPUT)

missing = []
for _, source, name in refs:
    text = (ROOT / sources[source]).read_text(encoding='utf-8')
    if not re.search(r'\bdef\s+'+re.escape(name)+r'\s*\(', text):
        missing.append(name)
if missing:
    raise RuntimeError('Missing test references: '+', '.join(missing))
from app.automation_policy import automation_policy
assert automation_policy(example['automation']) == example['automation']
with zipfile.ZipFile(OUTPUT) as z:
    xml = z.read('word/document.xml').decode('utf-8')
    settings = z.read('word/settings.xml').decode('utf-8')
    assert '<w:drawing' not in xml
    assert 'w:documentProtection' not in settings
    assert all(f'FR-A01-EX{i:02d}' in xml for i in range(1,13))
qa = {
    'document': str(OUTPUT), 'sha256': hashlib.sha256(OUTPUT.read_bytes()).hexdigest(),
    'native_editable_text_and_tables': True, 'document_protection': False,
    'requirements': [f'FR-A01-EX{i:02d}' for i in range(1,13)],
    'test_references': [{'requirement':'FR-A01-'+rid,'path':sources[s],'function':n} for rid,s,n in refs],
    'missing_test_functions': missing,
    'configuration_validated_by_project_policy': True,
    'smoke_source': 'data/qa/a01-code-1170faa09e/result.json',
    'live_github_pr_verified': False, 'full_suite_count_asserted': False,
    'render': {'status':'pending'},
}
(BUILD/'document-qa.json').write_text(json.dumps(qa, ensure_ascii=False, indent=2), encoding='utf-8')
(BUILD/'automation-example.json').write_text(json.dumps(example, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'output':str(OUTPUT),'bytes':OUTPUT.stat().st_size,'requirements':12,'test_references':len(refs)},ensure_ascii=False))
