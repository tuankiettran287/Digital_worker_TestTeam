import zipfile
from pathlib import Path
import os
import stat
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse

from app.reports import Reports, register_routes
from app.store import DomainError, Store


def setup_report(tmp_path, *, missing=False):
    store = Store(tmp_path / 'reports.sqlite3')
    store.add_user('pm', 'PM', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'pm-token')
    actor = store.authenticate('pm-token')
    project = store.create_project(actor, {'name': '<script>Project</script>', 'repo': '', 'auto_sync': False})
    store.commission(actor, project['id'], 'DW-T01', {key: 'pm' for key in
                     ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')})
    job = store.enqueue(project['id'], 'DW-T01', '<img src=x onerror=alert(1)>', {'body': 'private input'},
                        'manual', 'source', '1', '', 'pm')
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {
        'summary': 'Testing result', 'markdown': '<script>alert(2)</script> password=super-secret',
        'missing_information': ['Need acceptance criteria'] if missing else [], 'evidence': ['local evidence'],
        'execution': {'phase': 'local_completed', 'publication': 'local', 'test_status': 'failed',
                      'workspace': 'C:/private/checkout', 'patch': 'diff --git a/tests/test_login.py b/tests/test_login.py\n+assert login()',
                      'checks': [{'argv': ['pytest'], 'status': 'failed', 'exit_code': 1,
                                  'tail': 'assert 1 == 2', 'log_path': 'C:/private/log'}]}})
    return store, actor, project, job, Reports(store)


def test_report_is_durable_escaped_redacted_and_excludes_private_paths(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    listing = reports.job(actor, job['id'])
    assert listing['items'][0]['draft'] is True
    assert listing['items'][0]['test_status'] == 'failed'
    md = reports.file(actor, job['id'], 'md').read_text(encoding='utf-8')
    html = reports.file(actor, job['id'], 'html').read_text(encoding='utf-8')
    assert 'super-secret' not in md
    assert 'C:/private' not in md
    assert 'private input' not in md
    assert 'assert 1 == 2' in md and 'assert login()' in md
    assert '<script>' not in html and '<img src=' not in html
    assert '&lt;script&gt;' in html
    assert 'failed' in md and 'verified: false' in md
    assert reports.file(actor, job['id'], 'zip').is_relative_to(tmp_path / 'reports')
    with zipfile.ZipFile(reports.file(actor, job['id'], 'zip')) as archive:
        assert set(archive.namelist()) == {'report.md', 'report.html', 'manifest.json'}


def test_report_refreshes_review_completion_and_recovers_missing_files_idempotently(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    reports.reconcile()
    path = reports.file(actor, job['id'], 'md')
    original_stamp = path.stat().st_mtime_ns
    Reports(store).reconcile()
    assert path.stat().st_mtime_ns == original_stamp
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve', 'Reviewed', 1)
    store.complete(actor, job['id'], 'Handed over', 1)
    reports.reconcile()
    listing = reports.job(actor, job['id'])['items'][0]
    assert listing['draft'] is False
    assert listing['job_status'] == 'completed'
    assert 'verified: false' in path.read_text(encoding='utf-8')
    path.unlink()
    Reports(store).reconcile()
    assert path.exists()


def test_missing_input_report_never_claims_pass_or_completion(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path, missing=True)
    item = reports.job(actor, job['id'])['items'][0]
    assert item['draft'] is True and item['job_status'] == 'needs_input'
    assert item['test_status'] == 'failed' and item['verified'] is False
    assert 'Need acceptance criteria' in reports.file(actor, job['id'], 'md').read_text(encoding='utf-8')


def test_report_versions_retain_each_artifact(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    first = store.detail(actor, job['id'])['artifacts'][0]
    store.review(actor, job['id'], first['id'], 'revise', 'Refine coverage', 0)
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary': 'New version', 'markdown': 'v2',
                 'missing_information': [], 'evidence': []})
    listing = reports.job(actor, job['id'])
    assert [item['version'] for item in listing['items']] == [2, 1]
    assert 'v2' in reports.file(actor, job['id'], 'md', version=2).read_text(encoding='utf-8')
    assert 'assert login()' in reports.file(actor, job['id'], 'md', version=1).read_text(encoding='utf-8')


def test_reports_scope_every_listing_download_and_project_archive(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    outsider = {'id': 'other', 'roles': ['owner'], 'projects': ['other-project']}
    for action in (lambda: reports.job(outsider, job['id']), lambda: reports.file(outsider, job['id'], 'md'),
                   lambda: reports.project(outsider, project['id']), lambda: reports.project_zip(outsider, project['id'])):
        with pytest.raises(DomainError) as denied:
            action()
        assert denied.value.status == 403
    with zipfile.ZipFile(reports.project_zip(actor, project['id'])) as archive:
        assert len(archive.namelist()) == 3
        assert all(name.startswith(job['id'] + '/v1/') for name in archive.namelist())


def test_download_rejects_unsafe_database_identifiers_and_unknown_formats(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    with pytest.raises(DomainError):
        reports.file(actor, job['id'], '../../outside')
    with store.transaction() as db:
        db.execute('UPDATE projects SET id=? WHERE id=?', ('../outside', project['id']))
        db.execute('UPDATE jobs SET project_id=? WHERE id=?', ('../outside', job['id']))
    with pytest.raises(DomainError):
        reports.file(actor, job['id'], 'md')
    assert not (tmp_path / 'outside').exists()


def test_scoped_routes_download_reports_and_show_empty_state(tmp_path):
    store, actor, project, job, reports = setup_report(tmp_path)
    app = FastAPI()
    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse({'detail': error.detail}, status_code=error.status)
    class Runtime:
        pass
    runtime = Runtime()
    runtime.reports = reports
    register_routes(app, store, runtime, lambda: actor)
    with TestClient(app) as client:
        listing = client.get(f'/api/jobs/{job["id"]}/reports').json()
        for kind, path in listing['items'][0]['downloads'].items():
            result = client.get(path)
            assert result.status_code == 200
            assert 'attachment' in result.headers['content-disposition']
        assert client.get(f'/api/projects/{project["id"]}/reports.zip').status_code == 200
        empty = store.create_project(actor, {'name': 'Empty', 'repo': '', 'auto_sync': False})
        assert client.get(f'/api/projects/{empty["id"]}/reports').json()['items'] == []
        assert client.get(f'/api/projects/{empty["id"]}/reports.zip').status_code == 409


def test_runtime_saves_reports_after_processing_and_recovers_existing_results(tmp_path):
    from app.runtime import Runtime
    store, actor, project, job, reports = setup_report(tmp_path)
    class Runner:
        def run(self, *args, **kwargs):
            return {'summary': 'Test design', 'markdown': 'Cases', 'missing_information': [], 'evidence': []}
    class GitHub:
        pass
    runtime = Runtime(store, runner=Runner(), github=GitHub())
    assert (tmp_path / 'reports' / project['id'] / job['id'] / 'v1' / 'report.md').exists()
    next_job = store.enqueue(project['id'], 'DW-T01', 'Next test design', {'body': 'AC'},
                             'manual', 'next', '1', '', 'pm')
    assert runtime.process_one() is True
    assert (tmp_path / 'reports' / project['id'] / next_job['id'] / 'v1' / 'report.zip').exists()


def test_download_does_not_follow_report_file_symlink_outside_report_root(tmp_path, monkeypatch):
    store, actor, project, job, reports = setup_report(tmp_path)
    path = reports.file(actor, job['id'], 'md')
    outside = tmp_path / 'private.txt'
    outside.write_text('private content', encoding='utf-8')
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        # Windows commonly disables unprivileged symlink creation. Exercise the
        # identical OS-resolution boundary without requiring elevated tests.
        path.write_text('link placeholder', encoding='utf-8')
        real_resolve = Path.resolve
        monkeypatch.setattr(Path, 'resolve', lambda candidate, *args, **kwargs:
                            outside if candidate == path else real_resolve(candidate, *args, **kwargs))
    with pytest.raises(DomainError):
        reports.file(actor, job['id'], 'md')


def test_verification_and_reopening_refresh_report_separately_from_job_completion(tmp_path):
    from app.work_cases import WorkCases
    from app.autonomy import Autonomy
    store, actor, project, job, reports = setup_report(tmp_path)
    Autonomy(store)
    cases = WorkCases(store)
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve', '', 0)
    store.complete(actor, job['id'], 'Delivered evidence', 0)
    cases.reconcile()
    case = cases.list(actor)[0]
    assert reports.job(actor, job['id'])['items'][0]['verified'] is False
    cases.verify(actor, case['id'], 'Verified AC', ['Acceptance evidence'])
    assert reports.job(actor, job['id'])['items'][0]['verified'] is True
    cases.reopen(actor, case['id'], 'Additional requirements')
    assert reports.job(actor, job['id'])['items'][0]['verified'] is False


@pytest.mark.parametrize('alias_directory', [False, True])
def test_download_rejects_cross_project_filesystem_aliases(tmp_path, monkeypatch, alias_directory):
    store, actor, project, job, reports = setup_report(tmp_path)
    original = reports.file(actor, job['id'], 'md')
    other_directory = reports.root / 'other-project' / 'other-job' / 'v1'
    other_directory.mkdir(parents=True)
    (other_directory / 'report.md').write_text('Other project confidential result', encoding='utf-8')
    candidate = original.parent if alias_directory else original
    target = other_directory if alias_directory else other_directory / 'report.md'
    real_resolve = Path.resolve
    monkeypatch.setattr(Path, 'resolve', lambda path, *args, **kwargs:
                        target if path == candidate else real_resolve(path, *args, **kwargs))
    with pytest.raises(DomainError):
        reports.file(actor, job['id'], 'md')


@pytest.mark.skipif(os.name != 'nt', reason='Windows junction regression')
@pytest.mark.parametrize('junction_at', ['version', 'root'])
def test_report_generation_rejects_real_windows_junction(tmp_path, junction_at):
    store, actor, project, job, reports = setup_report(tmp_path)
    alias = reports.root / project['id'] / job['id'] / 'v1' if junction_at == 'version' else reports.root
    alias.parent.mkdir(parents=True, exist_ok=True)
    victim = reports.root / 'other-project' / 'other-job' / 'v1' if junction_at == 'version' else tmp_path / 'other-reports'
    victim.mkdir(parents=True)
    victim_file = victim / 'report.md'
    victim_file.write_text('Other project confidential result', encoding='utf-8')
    environment = {**os.environ, 'DW_TEST_JUNCTION_LINK': str(alias), 'DW_TEST_JUNCTION_TARGET': str(victim)}
    subprocess.run(['powershell', '-NoProfile', '-Command',
        '$ErrorActionPreference="Stop"; New-Item -ItemType Junction -Path $env:DW_TEST_JUNCTION_LINK -Target $env:DW_TEST_JUNCTION_TARGET | Out-Null'],
        env=environment, check=True, capture_output=True, timeout=15)
    try:
        reports = Reports(store)
        with pytest.raises(DomainError):
            reports.job(actor, job['id'])
        assert victim_file.read_text(encoding='utf-8') == 'Other project confidential result'
    finally:
        assert alias.is_relative_to(tmp_path)
        assert alias.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        alias.rmdir()


def test_terminal_a01_report_retains_recorded_checks_before_any_artifact_exists(tmp_path):
    from app.automation import AutomationExecutor
    store, actor, project, job, reports = setup_report(tmp_path)
    store.commission(actor, project['id'], 'DW-A01', {key: 'pm' for key in
                     ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')})
    a01 = store.enqueue(project['id'], 'DW-A01', 'Automation', {'body': 'Approved TC', 'approved_testcase': True},
                        'manual', 'automation', '1', '', 'pm')
    claim = store.claim()
    executor = AutomationExecutor(store)
    executor._ensure(claim, project)
    executor._save(a01['id'], phase='committing', test_status='passed', patch='+assert actual == expected',
                   checks=[{'argv': ['pytest'], 'status': 'passed', 'exit_code': 0, 'tail': '2 passed',
                            'log_path': 'C:/private/log'}])
    store.fail(a01['id'], claim['claim_token'], 'Local commit failed')
    item = reports.job(actor, a01['id'])['items'][0]
    assert item['version'] == 0 and item['job_status'] == 'exception' and item['draft'] is True
    assert item['test_status'] == 'passed'
    markdown = reports.file(actor, a01['id'], 'md').read_text(encoding='utf-8')
    assert '2 passed' in markdown and 'assert actual == expected' in markdown
    assert 'Local commit failed' in markdown and 'verified: false' in markdown
    assert 'C:/private' not in markdown


def test_interrupted_zip_refresh_is_retried_after_restart(tmp_path, monkeypatch):
    store, actor, project, job, reports = setup_report(tmp_path)
    reports.job(actor, job['id'])
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve', '', 0)
    store.complete(actor, job['id'], 'Delivered', 0)
    def fail_archive(*args):
        raise OSError('Disk write interrupted')
    monkeypatch.setattr(reports, '_zip', fail_archive)
    with pytest.raises(OSError):
        reports.job(actor, job['id'])
    recovered = Reports(store)
    recovered.reconcile()
    with zipfile.ZipFile(recovered.file(actor, job['id'], 'zip')) as archive:
        assert 'Job status: completed' in archive.read('report.md').decode('utf-8')
