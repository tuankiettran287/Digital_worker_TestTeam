"""Private, durable Testing report projections; exporting never approves work."""

import html
import json
import os
import re
import stat
import tempfile
import threading
import zipfile
from pathlib import Path

from fastapi import Depends
from fastapi.responses import FileResponse

from app.connectors import redact
from app.store import DomainError, digest


_LOCK = threading.RLock()
_SYSTEM = {'id': 'reports', 'roles': [], 'projects': ['*']}
_FORMATS = {'md': 'text/markdown', 'html': 'text/html', 'zip': 'application/zip'}
_TERMINAL = {'completed', 'exception', 'rejected', 'cancelled', 'superseded'}


def _clean(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


class Reports:
    def __init__(self, store):
        self.store = store
        # Resolve the data directory, preserving the reports component so an
        # existing root junction cannot silently redefine the export boundary.
        self.root = store.path.parent.resolve() / 'reports'
        self.errors = []

    def _path(self, *parts):
        if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', str(part)) for part in parts):
            raise DomainError(422, 'Mã báo cáo không hợp lệ.')
        expected = self.root.joinpath(*(str(part) for part in parts))
        return self._checked(expected)

    def _checked(self, expected):
        # Scope is the exact project/job/version location, including Windows
        # junctions; being somewhere inside the global reports root is too broad.
        if not expected.is_relative_to(self.root):
            raise DomainError(422, 'Đường dẫn báo cáo không hợp lệ.')
        for candidate in (expected, *expected.parents):
            if not candidate.is_relative_to(self.root):
                break
            try:
                attributes = candidate.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(attributes.st_mode) or getattr(attributes, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400):
                raise DomainError(422, 'File báo cáo không được đi qua symlink hoặc junction.')
        try:
            path = expected.resolve()
        except (OSError, RuntimeError):
            raise DomainError(422, 'Đường dẫn báo cáo không hợp lệ.') from None
        if path != expected or not path.is_relative_to(self.root):
            raise DomainError(422, 'Đường dẫn báo cáo không hợp lệ.')
        return path

    def _leaf(self, directory, filename):
        expected = directory / filename
        path = self._checked(expected)
        if not path.is_relative_to(directory):
            raise DomainError(422, 'Đường dẫn file báo cáo không hợp lệ.')
        return path

    @staticmethod
    def _atomic(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix='.report-', dir=path.parent)
        try:
            with os.fdopen(handle, 'wb') as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _case(self, job_id):
        with self.store.transaction() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_steps'").fetchone():
                return {'state': '', 'verified': False}
            row = db.execute('''SELECT c.state,c.verification FROM work_cases c
                JOIN case_steps s ON s.case_id=c.id WHERE s.job_id=?''', (job_id,)).fetchone()
        if not row:
            return {'state': '', 'verified': False}
        verification = json.loads(row['verification']) if row['verification'] else None
        verified = row['state'] == 'verified' and bool(verification and verification.get('evidence'))
        return {'state': row['state'], 'verified': verified,
                'verification': {key: verification.get(key) for key in ('actor', 'note', 'evidence', 'at')} if verified else None}

    def _snapshot(self, project, job, artifact):
        result = artifact['result'] if artifact else {}
        execution = result.get('execution') or {}
        if artifact is None and job['worker_id'] == 'DW-A01' and job['status'] in _TERMINAL:
            # A local commit/processing failure may precede artifact creation.
            # Preserve controller-recorded checks rather than claiming no tests
            # ran. Existing artifact reports always retain their own snapshot.
            with self.store.transaction() as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_runs'").fetchone():
                    run = db.execute('SELECT phase,repo,state FROM automation_runs WHERE job_id=? AND project_id=?',
                                     (job['id'], project['id'])).fetchone()
                    if run:
                        execution = {**json.loads(run['state']), 'phase': run['phase'], 'repo': run['repo']}
        # Explicit projection: never copy checkout contents, absolute paths, input,
        # employee context, environment, credentials or arbitrary execution fields.
        allowed = ('phase', 'publication', 'repo', 'branch', 'base_branch', 'base_commit', 'commit_sha',
                   'fix_round', 'revision_round', 'test_status', 'pr_url', 'changed_files', 'last_error')
        public_execution = {key: execution[key] for key in allowed if key in execution}
        public_execution['checks'] = [{key: check[key] for key in
            ('argv', 'kind', 'status', 'exit_code', 'tail', 'round', 'fix_round', 'revision_round', 'duration_seconds')
            if key in check} for check in execution.get('checks', [])]
        if execution.get('patch'):
            public_execution['patch'] = str(execution['patch'])[:200000]
        case = self._case(job['id'])
        version = artifact['version'] if artifact else 0
        current_version = self.store.detail(_SYSTEM, job['id'])['artifacts']
        current_version = current_version[-1]['version'] if current_version else 0
        return _clean({'schema': 1, 'project': {'id': project['id'], 'name': project['name'], 'repo': project['repo'],
                    'github_mode': project.get('github_mode', 'read_only')},
                'job': {key: job.get(key) for key in ('id', 'worker_id', 'title', 'status', 'source_kind', 'source_url',
                                                   'created_at', 'updated_at', 'error', 'validator')},
                'artifact': {'id': artifact['id'] if artifact else '', 'version': version,
                             'decision': artifact.get('decision') if artifact else None,
                             'created_at': artifact.get('created_at') if artifact else None,
                             'current': version == current_version},
                'draft': job['status'] != 'completed' or version != current_version or bool(result.get('missing_information')),
                'case': case, 'result': {key: result.get(key) for key in
                    ('summary', 'markdown', 'missing_information', 'evidence', 'team_decision')},
                'execution': public_execution})

    @staticmethod
    def _markdown(snapshot):
        job, artifact, result = snapshot['job'], snapshot['artifact'], snapshot['result']
        lines = ['# Testing report: ' + job['title'], '',
                 'Report: ' + ('DRAFT / bản nháp' if snapshot['draft'] else 'Completed work / kết quả bàn giao'),
                 'Project: ' + snapshot['project']['name'], 'Job: ' + job['id'], 'Worker: ' + job['worker_id'],
                 'Artifact version: ' + str(artifact['version']), 'Current artifact: ' + str(artifact['current']).lower(),
                 'Job status: ' + job['status'], 'Review decision: ' + str(artifact['decision'] or 'pending'),
                 'Case state: ' + str(snapshot['case']['state'] or 'not recorded'),
                 'verified: ' + str(snapshot['case']['verified']).lower(),
                 'Test status: ' + str(snapshot['execution'].get('test_status') or 'not_run / chưa có bằng chứng chạy'),
                 'Updated: ' + str(job['updated_at']), '',
                 'Exporting a report does not approve tests or verify the case.',
                 'Xuất báo cáo không thay thế duyệt kết quả hoặc xác minh hồ sơ.', '',
                 '## Source', str(job.get('source_url') or job['source_kind']), '',
                 '## Summary', str(result.get('summary') or 'Chưa có kết quả chuyên môn.'), '',
                 '## Result', str(result.get('markdown') or '')]
        if job.get('error'):
            lines.extend(['', '## Processing error', job['error']])
        for title, value in [('Missing information', result.get('missing_information')), ('Evidence', result.get('evidence')),
                             ('Team decision', result.get('team_decision')), ('Execution evidence', snapshot['execution']),
                             ('Case verification', snapshot['case'].get('verification'))]:
            if value:
                lines.extend(['', '## ' + title, json.dumps(value, ensure_ascii=False, indent=2)])
        return '\n'.join(lines) + '\n'

    def _ensure(self, project, job, artifact):
        snapshot = self._snapshot(project, job, artifact)
        version = snapshot['artifact']['version']
        directory = self._path(project['id'], job['id'], 'v' + str(version))
        fingerprint = digest(json.dumps(snapshot, sort_keys=True, ensure_ascii=False))
        manifest_path = self._leaf(directory, 'manifest.json')
        try:
            previous = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            previous = {}
        files = {kind: self._leaf(directory, 'report.' + kind) for kind in _FORMATS}
        if previous.get('fingerprint') != fingerprint or any(not path.is_file() for path in files.values()):
            markdown = self._markdown(snapshot)
            rendered = ('<!doctype html><html lang="vi"><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width, initial-scale=1">'
                        '<title>Testing report</title><body><main><pre style="white-space:pre-wrap;overflow-wrap:anywhere">' +
                        html.escape(markdown) + '</pre></main></body></html>')
            manifest = {'fingerprint': fingerprint, **snapshot}
            for name, content in [('report.md', markdown), ('report.html', rendered)]:
                self._atomic(self._leaf(directory, name), content.encode('utf-8'))
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8')
            self._zip(files['zip'], [(files['md'], 'report.md'), (files['html'], 'report.html'),
                                     (manifest_bytes, 'manifest.json')])
            # Commit the fingerprint only after every format is durable. An
            # interrupted archive refresh must be retried after restart.
            self._atomic(manifest_path, manifest_bytes)
        prefix = '/api/jobs/' + job['id'] + '/reports/'
        return {'job_id': job['id'], 'title': job['title'], 'version': version, 'draft': snapshot['draft'],
                'job_status': job['status'], 'decision': snapshot['artifact']['decision'],
                'verified': snapshot['case']['verified'], 'test_status': snapshot['execution'].get('test_status', 'not_run'),
                'downloads': {kind: prefix + kind + '?version=' + str(version) for kind in _FORMATS}}

    @classmethod
    def _zip(cls, path, entries):
        import io
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            for source, name in entries:
                if isinstance(source, bytes):
                    archive.writestr(name, source)
                else:
                    archive.write(source, name)
        cls._atomic(path, stream.getvalue())

    def job(self, actor, job_id):
        with _LOCK:
            detail = self.store.detail(actor, job_id)
            job = detail['job']
            project = self.store.project(job['project_id'], actor)
            artifacts = detail['artifacts'] or ([None] if job['status'] in _TERMINAL else [])
            return {'items': [self._ensure(project, job, artifact) for artifact in reversed(artifacts)]}

    def file(self, actor, job_id, kind, version=None):
        if kind not in _FORMATS:
            raise DomainError(404, 'Định dạng báo cáo không tồn tại.')
        listing = self.job(actor, job_id)
        item = next((item for item in listing['items'] if version is None or item['version'] == version), None)
        if not item:
            raise DomainError(409, 'Chưa có báo cáo cho phiên bản này. DW cần tạo kết quả trước khi xuất.')
        job = self.store.detail(actor, job_id)['job']
        return self._leaf(self._path(job['project_id'], job_id, 'v' + str(item['version'])), 'report.' + kind)

    def project(self, actor, project_id):
        self.store.project(project_id, actor)
        items, errors = [], []
        for job in self.store.jobs(actor, project_id):
            try:
                items.extend(self.job(actor, job['id'])['items'])
            except OSError:
                errors.append({'job_id': job['id'], 'message': 'Không thể lưu báo cáo; vui lòng thử lại.'})
        return {'items': items, 'errors': errors,
                'download_zip': '/api/projects/' + project_id + '/reports.zip' if items else None}

    def project_zip(self, actor, project_id):
        with _LOCK:
            listing = self.project(actor, project_id)
            if listing['errors']:
                raise DomainError(503, 'Một số báo cáo chưa được lưu. Thử lại trước khi tải bộ báo cáo.')
            if not listing['items']:
                raise DomainError(409, 'Dự án chưa có kết quả để xuất báo cáo.')
            entries = []
            for item in listing['items']:
                prefix = item['job_id'] + '/v' + str(item['version']) + '/'
                directory = self._path(project_id, item['job_id'], 'v' + str(item['version']))
                entries.extend((self._leaf(directory, name), prefix + name) for name in ('report.md', 'report.html', 'manifest.json'))
            path = self._leaf(self._path(project_id), 'reports.zip')
            self._zip(path, entries)
            return path

    def reconcile(self):
        self.errors = []
        for project in self.store.projects(_SYSTEM):
            try:
                self.errors.extend(self.project(_SYSTEM, project['id'])['errors'])
            except (OSError, DomainError):
                self.errors.append({'project_id': project['id'], 'message': 'Không thể lưu báo cáo; vui lòng thử lại.'})
        return self.errors


def register_routes(app, store, runtime, current_user):
    @app.get('/api/jobs/{job_id}/reports')
    def job_reports(job_id: str, actor=Depends(current_user)):
        return runtime.reports.job(actor, job_id)

    @app.get('/api/jobs/{job_id}/reports/{kind}')
    def report_file(job_id: str, kind: str, version: int | None = None, actor=Depends(current_user)):
        path = runtime.reports.file(actor, job_id, kind, version)
        return FileResponse(path, media_type=_FORMATS[kind], filename=f'{job_id}-{path.parent.name}.{kind}')

    @app.get('/api/projects/{project_id}/reports')
    def project_reports(project_id: str, actor=Depends(current_user)):
        return runtime.reports.project(actor, project_id)

    @app.get('/api/projects/{project_id}/reports.zip')
    def project_reports_zip(project_id: str, actor=Depends(current_user)):
        return FileResponse(runtime.reports.project_zip(actor, project_id), media_type='application/zip',
                            filename=f'{project_id}-testing-reports.zip')
