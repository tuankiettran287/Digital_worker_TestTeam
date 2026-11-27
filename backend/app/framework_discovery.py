"""Project onboarding reads an owned checkout, then asks Codex to explain evidence."""

import json
import os
from pathlib import Path
import threading
import time

from app.connectors import CodexRunner, redact
from app.frameworks import inspect_files, metadata_files
from app.repository import GitRepository, RepositoryCancelled
from app.store import digest, now


def binding(project):
    return digest(json.dumps([project['repo'], project['automation']['base_branch'],
                              project['automation']['workdir']]))


class FrameworkDiscovery:
    def __init__(self, store, repository=None, runner=None, cancel_event=None):
        self.store = store
        self.repository = repository if repository is not None else GitRepository()
        self.runner = runner if runner is not None else CodexRunner(model=os.getenv('DW_CODEX_MODEL', ''), timeout=180)
        self.cancel_event = cancel_event or threading.Event()
        self.root = store.path.parent/'framework-discovery'

    def _guard(self, project):
        current = self.store.project(project['id'])
        if self.cancel_event.is_set() or not current['auto_sync'] or binding(current) != binding(project):
            raise RepositoryCancelled('Khảo sát repo đã bị hủy hoặc dự án đổi nguồn.')

    def _save(self, project, profile):
        with self.store.transaction() as db:
            current = self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?', (project['id'],)).fetchone())
            if self.cancel_event.is_set() or not current['auto_sync'] or binding(current) != binding(project):
                return False
            db.execute('UPDATE projects SET framework_profile=? WHERE id=?',
                       (json.dumps(profile, ensure_ascii=False), project['id']))
        return True

    def due(self, project):
        if not project['repo'] or not project['auto_sync'] or self.cancel_event.is_set():
            return False
        previous = project.get('framework_profile') or {}
        signature = binding(project)
        if previous.get('binding') == signature:
            if previous.get('status') in ('detected','needs_input'):
                return False
            if previous.get('retry_at', 0) > time.time():
                return False
        return True

    def poll(self, project):
        if not self.due(project):
            return False
        signature = binding(project)
        profile = {'status':'scanning', 'binding':signature, 'repo':project['repo'], 'started_at':now(),
                   'retry_at':time.time()+300, 'suites':[]}
        if not self._save(project, profile):
            return False
        try:
            workspace = self.root/project['id']/signature[:20]
            prepared = self.repository.prepare(project['repo'], workspace,
                'codex/dw-a01/framework-'+project['id']+'-'+signature[:10],
                base_branch=project['automation']['base_branch'], cancel_event=self.cancel_event,
                before_effect=lambda:self._guard(project))
            self._guard(project)
            snapshot = metadata_files(workspace)
            detected = inspect_files(snapshot, project['automation']['workdir'])
            analysis = self.runner.run('DW-M01', {
                'task_kind':'framework_discovery', 'repo':project['repo'], 'commit':prepared['base_commit'],
                'repository_files':snapshot, 'detected_testing':detected,
                'instruction':'Khảo sát framework/ngôn ngữ, vị trí test và cách chạy từ bằng chứng repo. '
                              'Phân biệt framework thực tế với đề xuất; chỉ dẫn file làm evidence. '
                              'Không yêu cầu PM nhập framework đã đọc được. Nếu chưa có framework hoặc nhiều suite, '
                              'nêu điểm chưa rõ và đề xuất phù hợp dưới dạng chưa áp dụng. Không khẳng định đã chạy test. '
                              'Chỉ trả phân tích; không cấp quyền hoặc tạo commands thực thi.'
            }, cancel_event=self.cancel_event, discovery=True)
            self._guard(project)
            profile.update(detected, analysis=json.loads(redact(json.dumps(analysis, ensure_ascii=False))),
                           commit=prepared['base_commit'], branch=prepared['base_branch'], completed_at=now(), retry_at=0)
            self._save(project, profile)
        except RepositoryCancelled:
            return False
        except Exception as error:
            profile.update(status='error', error=redact(str(error))[:1000], retry_at=time.time()+300)
            self._save(project, profile)
        return True
