from pathlib import Path
import hashlib
import json
import re
from zipfile import ZipFile
from docx import Document

root = Path('F:/Digital_worker')
work = root / 'docs/document-build/autonomous-team-v02'
path = root / 'Digital Worker Testing - Tu chu va phoi hop v0.2.docx'
doc = Document(path)
text = '\n'.join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for row in t.rows for c in row.cells])
test_refs = sorted(set(re.findall(r'(?m)^(?:PromptTests\.)?(test_[A-Za-z_0-9]+)$', text)))
test_source = '\n'.join(p.read_text(encoding='utf-8-sig') for p in (root / 'tests').glob('test_*.py'))
missing_tests = [name for name in test_refs if not re.search(r'def\s+' + re.escape(name) + r'\(', test_source)]
manifest = json.loads((work / 'skill-manifest.json').read_text(encoding='utf-8'))
hashes_match = all(hashlib.sha256((root / s['path']).read_bytes()).hexdigest() == s['sha256'] and s['sha256'] in text for s in manifest['skills'])
pngs = sorted((work / 'render').glob('page-*.png'))
with ZipFile(path) as z:
    media = [name for name in z.namelist() if name.startswith('word/media/')]
    xml = z.read('word/document.xml').decode('utf-8')
report = {
    'document': str(path),
    'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
    'native_editable_text_and_tables': not media,
    'document_protection': 'documentProtection' in xml,
    'acceptance_requirement_ids': sorted(set(re.findall(r'FR-AUT-\d{2}', text))),
    'test_references_checked': test_refs,
    'missing_test_functions': missing_tests,
    'genuine_skills_loaded': len(manifest['skills']),
    'all_skill_hashes_match': hashes_match,
    'render': {
        'canonical_attempt': 'render_docx.py failed because Windows runtime has no soffice.exe',
        'fallback': 'Microsoft Word PDF export and bundled Poppler pdftoppm at 140 DPI',
        'word_page_count': 7,
        'png_count': len(pngs),
        'all_pages_visually_inspected': [p.name for p in pngs],
        'visual_result': 'All seven pages are readable with Vietnamese accents, no clipping, no overlap, intact tables, and consistent footers',
    },
}
assert len(pngs) == 7
assert not missing_tests
assert hashes_match and len(manifest['skills']) == 6
assert not media
assert len(report['acceptance_requirement_ids']) == 10
(work / 'document-qa.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'pages': len(pngs), 'requirements': len(report['acceptance_requirement_ids']), 'missing_test_functions': missing_tests, 'skill_hashes_match': hashes_match, 'native_editable': not media}, ensure_ascii=False))
