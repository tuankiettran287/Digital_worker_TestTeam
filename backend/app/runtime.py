"""Persistent A1 processing and read-only GitHub issue synchronization."""

import asyncio
import json
import os
import threading
import time
from pathlib import Path

from app.connectors import CodexRunner, GitHubClient, redact
from app.autonomy import Autonomy, SCHEDULER, route_issue
from app.employees import EmployeeOffice
from app.issue_content import source_body
from app.roles import WORKERS
from app.store import DomainError, digest, now
from app.automation import AutomationExecutor
from app.github_reviews import GitHubReviews
from app.pr_reviews import PullReviewMonitor
from app.github_write import SourceChanged
from app.ci_monitor import ActionsMonitor
from app.work_cases import WorkCases
from app.email_notifications import EmailNotifications
from app.meetings import Meetings
from app.reports import Reports


class InstanceLock:
    def __init__(self, directory):
        self.path = Path(directory) / 'runtime.lock'
        self.file = None

    def acquire(self):
        self.file = self.path.open('a+b')
        self.file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                if self.path.stat().st_size == 0:
                    self.file.write(b'0')
                    self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.file.close()
            self.file = None
            raise RuntimeError('Một tiến trình Digital Worker đang sử dụng thư mục dữ liệu này.') from error

    def close(self):
        if self.file:
            self.file.close()
            self.file = None


class Runtime:
    def __init__(self, store, runner=None, github=None, writer=None, automation=None, reviews=None, actions=None, ci_writer=None, frameworks=None):
        self.store = store
        self.runner = runner or CodexRunner(model=os.getenv('DW_CODEX_MODEL', ''), timeout=int(os.getenv('DW_CODEX_TIMEOUT', '600')))
        self.github = github or GitHubClient()
        self.office = EmployeeOffice(store)
        self.autonomy = Autonomy(store, writer=writer, source_reader=self.read_source,ci_writer=ci_writer)
        self.automation=automation or AutomationExecutor(store,source_reader=self.read_source)
        review_client=reviews if reviews is not None else GitHubReviews() if github is None else None
        self.pr_reviews=PullReviewMonitor(store,client=review_client)
        self.automation.review_guard=self.pr_reviews.guard
        self.stopping = threading.Event()
        self.ai_lock = threading.Lock()
        self.framework_start_lock = threading.Lock()
        self.framework_thread = None
        from app.framework_discovery import FrameworkDiscovery
        self.frameworks = frameworks if frameworks is not None else FrameworkDiscovery(store, cancel_event=self.stopping) if github is None and runner is None else None
        if actions is None and github is None:
            from app.github_actions import GitHubActions
            actions=GitHubActions()
        self.ci=ActionsMonitor(store,client=actions,cancel_event=self.stopping)
        self.automation.ci_guard=self.ci.guard
        self.autonomy.ci_guard=self.ci.guard
        self.current = None
        self.sync_lock = threading.Lock()
        self.next_sync = {}
        self.next_reviews={}
        self.next_actions={}
        self.cases=WorkCases(store)
        self.notifications=EmailNotifications(store)
        self.notification_error=''
        self.meetings=Meetings(store)
        self.reports=Reports(store)
        self.reports.reconcile()

    def read_source(self, repo, number):
        if hasattr(self.github,'issue'):
            return self.github.issue(repo,number)
        return next((issue for issue in self.github.issues(repo) if issue['number']==number),None)

    def stop(self):
        self.stopping.set()
        if self.framework_thread and self.framework_thread is not threading.current_thread():
            self.framework_thread.join(timeout=5)
        if self.current:
            self.current[1].set()

    def cancel(self, project_id, worker_id=None):
        current = self.current
        if current and current[0]['project_id'] == project_id and (worker_id is None or current[0]['worker_id'] == worker_id):
            if not self.store.claim_valid(current[0]['id'], current[0]['claim_token']):
                current[1].set()
            elif current[0]['source_kind']=='meeting_turn':
                if not self.meetings.valid(current[0]):
                    current[1].set()
            elif current[0]['input'].get('ci_source'):
                try:
                    self.ci.guard(current[0],self.store.project(project_id))
                except (SourceChanged,DomainError):
                    current[1].set()
            elif current[0]['worker_id']=='DW-A01':
                try:
                    self.pr_reviews.guard(current[0],self.store.project(project_id),self.automation._load(current[0]['id']))
                except SourceChanged:
                    current[1].set()

    def process_one(self):
        if not self.ai_lock.acquire(blocking=False):
            return False
        try:
            return self._process_one()
        finally:
            self.ai_lock.release()

    def _process_one(self):
        self.meetings.reconcile()
        self.cases.reconcile()
        job = self.store.claim()
        if not job:
            return False
        cancel_event = threading.Event()
        self.current = (job, cancel_event)
        try:
            if job['source_kind']=='meeting_turn':
                if not self.meetings.valid(job):
                    raise DomainError(409, 'Lượt phát biểu không có quyền cuộc họp hợp lệ.')
                if self.stopping.is_set():
                    cancel_event.set()
                    return True
                payload = self.meetings.payload(job)
                result = self.runner.run(job['worker_id'], payload, meeting=True, cancel_event=cancel_event)
                if not cancel_event.is_set():
                    self.meetings.complete(job, result)
                return True
            self.autonomy.team.started(job['id'])
            project = self.store.project(job['project_id'])
            inspector = {'id': 'runtime', 'projects': ['*'], 'roles': []}
            worker = next(worker for worker in self.store.workers(inspector, project['id']) if worker['id'] == job['worker_id'])
            if self.stopping.is_set() or worker['state'] != 'active':
                cancel_event.set()
                return True
            context = self.office.context(job)
            self.ci.guard(job,project,live=True)
            payload = self.store.capture_context(job['id'], job['claim_token'], context)
            missing = []
            execute_automation=self.automation.enabled(job,project)
            if job['worker_id'] == 'DW-A01':
                if not job['input'].get('approved_testcase') and not job['input'].get('automation_maintenance'):
                    missing.append('Cần xác nhận test case đã được người phụ trách duyệt cho automation.')
                from app.frameworks import framework_notes
                if not execute_automation and not framework_notes(project).strip():
                    missing.append('PM cần cấu hình framework automation và quy ước của dự án.')
            if missing:
                result = {'summary': 'Cần bổ sung đầu vào trước khi thiết kế script.', 'markdown': '\n'.join('- ' + item for item in missing), 'missing_information': missing, 'evidence': [job['source_url']] if job['source_url'] else []}
            elif execute_automation:
                result=self.automation.execute(job,payload,project,cancel_event=cancel_event)
            else:
                from app.frameworks import framework_notes
                result = self.runner.run(job['worker_id'], payload, framework_notes=framework_notes(project), feedback=job['feedback'], cancel_event=cancel_event)
            if not cancel_event.is_set():
                self.ci.guard(job,project,live=True)
                if self.store.finish(job['id'], job['claim_token'], result):
                    self.pr_reviews.acknowledge(job['id'])
                    self.autonomy.prepare(job['id'])
        except Exception as error:
            if isinstance(error,DomainError) and job['input'].get('ci_source') and not self.store.claim_valid(job['id'],job['claim_token']):
                cancel_event.set()
            if not cancel_event.is_set():
                if job['source_kind']=='meeting_turn':
                    self.meetings.fail(job, redact(str(error))[:1000])
                else:
                    self.store.fail(job['id'], job['claim_token'], redact(str(error))[:1000])
        finally:
            if cancel_event.is_set():
                self.store.release(job['id'], job['claim_token'])
            if job['source_kind']=='meeting_turn':
                self.meetings.reconcile()
            self.current = None
            self.reports.reconcile()
        return True

    async def process(self):
        while not self.stopping.is_set():
            await asyncio.to_thread(self.process_one)
            await asyncio.sleep(1)

    def sync(self, project_id, actor):
        self.store.authorize(actor, project_id, ('owner', 'assigner'))
        project = self.store.project(project_id)
        if not project['repo']:
            raise DomainError(422, 'PM cần gán repo GitHub cho dự án trước khi đồng bộ.')
        if not self.sync_lock.acquire(blocking=False):
            raise DomainError(409, 'Đang có lượt đồng bộ. Thử lại sau.')
        try:
            issues = self.github.issues(project['repo'])
            workers = {worker['id']: worker for worker in self.store.workers(actor, project_id)}
            known = {job['id'] for job in self.store.jobs(actor, project_id)}
            created = skipped = 0
            observed = set()
            observed_sources = set()
            for issue in issues:
                payload = {**issue, 'body': redact(source_body(issue['body'])), 'title': redact(issue['title']), 'source_kind': 'github'}
                if self.autonomy.owns_ci_issue(project,payload):
                    continue
                labels = {label.lower() for label in issue['labels']}
                payload['approved_testcase'] = bool(labels.intersection({'dw:approved-testcase','test-case:approved','qa:approved','approved-testcase'}))
                if payload['approved_testcase']:
                    payload['testcase_approval']={'kind':'github_label','grant':'configured_project_approval_label','repo':project['repo'],
                                                  'issue_number':issue['number'],'url':issue['url'],'labels':sorted(labels.intersection({'dw:approved-testcase','test-case:approved','qa:approved','approved-testcase'})),
                                                  'observed_at':now()}
                eligible = self.autonomy.observe(project, payload)
                source_key = project['repo'] + '#' + str(issue['number'])
                observed_sources.add(source_key)
                explicit = any(role['label'] in labels for role in WORKERS.values())
                selected = route_issue(payload, workers) if explicit or (project['auto_sync'] and eligible) else []
                payload['autonomy'] = {'project_version':project['version'], 'publish_bug':bool(eligible and project['auto_sync']), 'team_workflow':bool(eligible and project['auto_sync']), 'background_only':bool(project['auto_sync'] or actor['id']=='scheduler')}
                content = {'title': payload['title'], 'body': payload['body'], 'labels': sorted(labels)}
                if payload.get('issue_type'):
                    content['issue_type'] = payload['issue_type'].casefold()
                for worker_id in selected:
                    observed.add((worker_id, source_key))
                    version = digest(json.dumps([content, project['version'], workers[worker_id]['version']], sort_keys=True, ensure_ascii=False))
                    self.store.invalidate_changed_source(project_id, worker_id, source_key, version, project['version'])
                    if not self.autonomy.requires_work(project,worker_id,payload):
                        continue
                    if workers[worker_id]['state'] != 'active':
                        skipped += 1
                        continue
                    job = self.store.enqueue(project_id, worker_id, payload['title'], payload, 'github', source_key, version, issue['url'], actor['id'], expected_version=project['version'], expected_worker_version=workers[worker_id]['version'])
                    if job['id'] in known:
                        skipped += 1
                    else:
                        known.add(job['id'])
                        created += 1
            self.store.reconcile_sources(project_id, observed, project['version'])
            with self.store.transaction() as db:
                self.store.check_binding(db, project_id, project['version'])
                for row in db.execute('SELECT source_key FROM observations WHERE project_id=?', (project_id,)).fetchall():
                    if row['source_key'] not in observed_sources:
                        db.execute('DELETE FROM observations WHERE project_id=? AND source_key=?', (project_id,row['source_key']))
            self.autonomy.invalidate_handoffs(project)
            self.cancel(project_id)
            self.store.record_sync(project_id, expected_version=project['version'])
            return {'created': created, 'skipped': skipped}
        except DomainError:
            raise
        except Exception as error:
            message = redact(str(error))[:1000]
            self.store.record_sync(project_id, message, expected_version=project['version'])
            raise DomainError(502, message) from error
        finally:
            self.sync_lock.release()

    def tick(self):
        if self.stopping.is_set():
            return
        self.store.escalate_due()
        for project in self.store.projects(SCHEDULER):
            if time.monotonic()>=self.next_actions.get(project['id'],0) or not project['auto_sync'] or not project['actions']['enabled']:
                self.ci.poll_project(project)
                self.next_actions[project['id']]=time.monotonic()+project['monitor_interval_seconds']
            if not project['auto_sync'] or not project['repo']:
                self.pr_reviews.poll_project(project)
                continue
            workers = {worker['id']:worker for worker in self.store.workers(SCHEDULER, project['id'])}
            if not any(worker['state']=='active' for worker in workers.values()):
                self.pr_reviews.poll_project(project)
                continue
            if time.monotonic() >= self.next_sync.get(project['id'], 0):
                try:
                    self.sync(project['id'], SCHEDULER)
                except DomainError:
                    pass
                self.next_sync[project['id']] = time.monotonic() + project['monitor_interval_seconds']
                project = self.store.project(project['id'])
            try:
                if time.monotonic()>=self.next_reviews.get(project['id'],0) or not project['automation']['monitor_reviews']:
                    self.pr_reviews.poll_project(project)
                    self.next_reviews[project['id']]=time.monotonic()+project['monitor_interval_seconds']
                self.cases.reconcile()
                self.autonomy.duties(project, workers)
                self.autonomy.approved_handoffs(project, workers)
                self.autonomy.invalidate_handoffs(project)
                self.autonomy.team.reconcile(project)
            except DomainError:
                continue
        self.autonomy.prepare_waiting()
        self.autonomy.deliver()
        self.cases.reconcile()
        self.reports.reconcile()

        # Repo survey must not hold up issue/CI intake for any project.
        if self.frameworks is not None and not self.stopping.is_set():
            with self.framework_start_lock:
                if self.framework_thread is None or not self.framework_thread.is_alive():
                    for project in self.store.projects(SCHEDULER):
                        if self.frameworks.due(project) and self.ai_lock.acquire(blocking=False):
                            self.framework_thread = threading.Thread(target=self._scan_framework,
                                args=(project,), name='dw-framework-survey', daemon=True)
                            self.framework_thread.start()
                            break

    def _scan_framework(self, project):
        try:
            self.frameworks.poll(project)
        finally:
            self.ai_lock.release()

    async def poll(self):
        while not self.stopping.is_set():
            await asyncio.to_thread(self.tick)
            await asyncio.sleep(2)

    async def notify(self):
        while not self.stopping.is_set():
            try:
                await asyncio.to_thread(self.notifications.tick)
                self.notification_error=''
            except Exception:
                # A mail outage must not stop the team's work. Durable rows
                # retain progress; status exposes the operational exception.
                self.notification_error='Bộ thông báo cần kiểm tra; các DW vẫn tiếp tục xử lý.'
            await asyncio.sleep(2)
