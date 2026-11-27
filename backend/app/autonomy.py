"""Standing responsibilities and recoverable Bug Writer publication/handoff."""

import json
import re
from datetime import datetime, timedelta, timezone

from app.employees import workday
from app.connectors import redact
from app.github_write import GitHubWriter, SourceChanged
from app.issue_content import content_fingerprint
from app.roles import WORKERS
from app.store import DomainError, digest, now, uid
from app.teamwork import Teamwork
from app.github_ci_issues import GitHubCIIssues

SCHEDULER = {'id':'scheduler', 'roles':['owner','assigner'], 'projects':['*']}


def route_issue(issue, workers):
    labels = {label.casefold().strip() for label in issue['labels']}
    explicit = [worker_id for worker_id, role in WORKERS.items() if role['label'] in labels]
    if explicit:
        return explicit
    text = (issue['title'] + '\n' + issue['body']).casefold()
    if labels.intersection({'automation-failure','test-failure','flaky','ci-failure'}) or re.search(r'(test|build|workflow|nightly|automation).{0,25}(fail|failed|failure|flaky)', text):
        return ['DW-A02']
    issue_type = issue.get('issue_type', '').casefold()
    title = issue['title'].casefold()
    if labels.intersection({'bug','defect','type:bug','type: bug','kind/bug','lỗi'}) or issue_type in ('bug','defect','lỗi') or re.search(r'\bbug\b|\bdefect\b|lỗi|not working|doesn.t work|\bcrash\b|\bbroken\b', title) or (re.search(r'actual result|thực tế', text) and re.search(r'expected result|kỳ vọng', text)):
        return ['DW-T02'] if workers.get('DW-T02', {}).get('state') == 'active' else ['DW-L01']
    approved = bool(labels.intersection({'dw:approved-testcase','test-case:approved','qa:approved','approved-testcase'}))
    if approved and (labels.intersection({'automation','automate','test-case','testcase','dw:approved-testcase'}) or 'automate' in text):
        return ['DW-A01']
    roles = []
    if labels.intersection({'story','user-story','feature','enhancement','requirement'}) or re.search(r'acceptance criteria|tiêu chí chấp nhận|\bac[- ]?\d+\b', text):
        roles.append('DW-T01')
    if labels.intersection({'release','test-plan','test-strategy','sprint-planning'}) or re.search(r'test strategy|test plan|kế hoạch kiểm thử', text):
        roles.append('DW-M01')
    return roles or ['DW-L01']


class Autonomy:
    def __init__(self, store, writer=None, source_reader=None, ci_writer=None):
        self.store = store
        self.writer = writer or GitHubWriter()
        self.ci_writer=ci_writer or GitHubCIIssues()
        self.source_reader=source_reader
        self.ci_guard=None
        self.team = Teamwork(store)
        with store.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS observations (
                    project_id TEXT NOT NULL,source_key TEXT NOT NULL,fingerprint TEXT NOT NULL,payload TEXT NOT NULL,
                    eligible INTEGER NOT NULL,first_seen TEXT NOT NULL,last_seen TEXT NOT NULL,PRIMARY KEY(project_id,source_key));
                CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY,job_id TEXT NOT NULL,artifact_id TEXT NOT NULL UNIQUE,project_id TEXT NOT NULL,
                    project_version INTEGER NOT NULL,repo TEXT NOT NULL,issue_number INTEGER NOT NULL,
                    target_kind TEXT NOT NULL,target TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'queued',
                    report TEXT NOT NULL,expected_source TEXT NOT NULL,result TEXT,attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT,last_error TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
            ''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(deliveries)')}
            if 'business_fingerprint' not in columns:
                db.execute("ALTER TABLE deliveries ADD COLUMN business_fingerprint TEXT NOT NULL DEFAULT ''")
                for row in db.execute('SELECT id,expected_source FROM deliveries').fetchall():
                    db.execute('UPDATE deliveries SET business_fingerprint=? WHERE id=?', (content_fingerprint(json.loads(row['expected_source'])),row['id']))
            if 'finalize_attempts' not in columns:
                db.execute('ALTER TABLE deliveries ADD COLUMN finalize_attempts INTEGER NOT NULL DEFAULT 0')
            for column,definition in {'worker_id':"TEXT NOT NULL DEFAULT 'DW-T02'",'effect_kind':"TEXT NOT NULL DEFAULT 'bug'",'route':"TEXT NOT NULL DEFAULT '{}'",'handoff_payload':"TEXT NOT NULL DEFAULT '{}'",'creation_state':"TEXT NOT NULL DEFAULT ''",'creation_title':"TEXT NOT NULL DEFAULT ''"}.items():
                if column not in columns:
                    db.execute(f'ALTER TABLE deliveries ADD COLUMN {column} {definition}')

    def observe(self, project, issue):
        key = project['repo'] + '#' + str(issue['number'])
        fingerprint = content_fingerprint(issue)
        with self.store.transaction() as db:
            self.store.check_binding(db, project['id'], project['version'])
            previous = db.execute('SELECT * FROM observations WHERE project_id=? AND source_key=?', (project['id'], key)).fetchone()
            eligible = bool(previous and (previous['eligible'] or previous['fingerprint'] != fingerprint))
            if not previous:
                if project['baseline_repo'] == project['repo']:
                    eligible = True
                else:
                    try:
                        started = datetime.fromisoformat(project['autonomy_started_at'])
                        moments = [datetime.fromisoformat(value) for value in (issue.get('created_at'),issue.get('updated_at')) if value]
                        moments = [moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment for moment in moments]
                        eligible = bool(moments) and max(moments) >= started
                    except (ValueError, TypeError):
                        eligible = False
            if project.get('github_mode','read_only')!='read_write':
                eligible=True  # Existing open backlog produces local Testing evidence only.
            db.execute('INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?)', (project['id'], key, fingerprint, json.dumps(issue, ensure_ascii=False), int(eligible), previous['first_seen'] if previous else now(), now()))
        return eligible

    def bug_requires_work(self, project, issue):
        with self.store.transaction() as db:
            return self._bug_requires_work(db, project, issue)

    @staticmethod
    def _bug_requires_work(db, project, issue):
        # An unsent queued operation cannot have changed the current GitHub report.
        # The latest operation that could have reached GitHub determines what is current.
        row = db.execute('''SELECT business_fingerprint FROM deliveries WHERE project_id=? AND repo=? AND issue_number=? AND worker_id='DW-T02'
            AND (state IN ('completed','confirmed','applying','requires_attention') OR attempts>0)
            ORDER BY created_at DESC LIMIT 1''', (project['id'],project['repo'],issue['number'])).fetchone()
        return not row or row['business_fingerprint'] != content_fingerprint(issue)

    def requires_work(self, project, worker_id, issue):
        with self.store.transaction() as db:
            if worker_id=='DW-A01' and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_runs'").fetchone():
                operations=db.execute('''SELECT * FROM automation_runs WHERE project_id=? AND repo=? AND source_key=? ORDER BY created_at DESC''',
                                      (project['id'],project['repo'],project['repo']+'#'+str(issue['number']))).fetchall()
                for operation in operations:
                    state=json.loads(operation['state'])
                    checkpoint=operation['phase']=='local_completed' or operation['remote_effect'] or any(state.get('publication_attempts',{}).values()) or state.get('pushed') or state.get('pr_url')
                    if checkpoint:
                        if operation['business_fingerprint']==content_fingerprint(issue):
                            return False
                        break
            row=db.execute('''SELECT business_fingerprint FROM deliveries WHERE project_id=? AND repo=? AND issue_number=? AND worker_id=?
                AND (state IN ('completed','confirmed','applying','requires_attention') OR attempts>0) ORDER BY created_at DESC LIMIT 1''',
                (project['id'],project['repo'],issue['number'],worker_id)).fetchone()
            return not row or row['business_fingerprint']!=content_fingerprint(issue)

    def owns_ci_issue(self, project, issue):
        # A marker is only a duplicate-intake hold, never authority to mutate.
        # Exact remote body/identity is verified separately by the publisher.
        markers=re.findall(r'\A<!-- digital-worker:ci-issue:v1:([A-Za-z0-9-]+) -->',issue['body'])
        if not markers:
            return False
        with self.store.transaction() as db:
            return any(db.execute("SELECT 1 FROM deliveries WHERE id=? AND project_id=? AND repo=? AND effect_kind='ci_bug' AND creation_state='posting' AND issue_number=0 AND result IS NULL AND state NOT IN ('completed','cancelled')",
                                  (marker,project['id'],project['repo'])).fetchone() for marker in markers)

    def prepare(self, job_id):
        # Reusing an earlier confirmed business result is still a local completion.
        # Read outside the SQLite write transaction so a slow source cannot lock the office.
        live_duplicate=None
        if self.source_reader:
            with self.store.transaction() as db:
                candidate=db.execute("SELECT * FROM jobs WHERE id=? AND worker_id='DW-T02' AND status IN ('awaiting_review','approved')",(job_id,)).fetchone()
                if candidate:
                    candidate=self.store.unpack(candidate)
                    root=self.team.source(candidate)
                    binding=self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?',(candidate['project_id'],)).fetchone())
                    earlier=db.execute("SELECT state,business_fingerprint FROM deliveries WHERE project_id=? AND repo=? AND issue_number=? AND worker_id='DW-T02' AND (state IN ('completed','confirmed','applying','requires_attention') OR attempts>0) ORDER BY created_at DESC LIMIT 1",(binding['id'],binding['repo'],root['number'] if root else 0)).fetchone()
                    check=bool(root and earlier and earlier['state']=='completed' and earlier['business_fingerprint']==content_fingerprint(root))
                else:
                    check=False
            if check:
                try:
                    current=self.source_reader(binding['repo'],root['number'])
                    live_duplicate=(binding['repo'],content_fingerprint(current) if current else None)
                except Exception as error:
                    with self.store.transaction() as db:
                        message='Chưa thể xác minh nguồn trước khi nối kết quả bug đã có: '+str(error)[:500]
                        db.execute('UPDATE jobs SET error=? WHERE id=?',(message,job_id))
                        if candidate['error']!=message:
                            self.store.audit(db,candidate['project_id'],job_id,'DW-T02','delivery_blocked',{'message':message})
                    return
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row or row['status'] not in ('awaiting_review','approved'):
                return
            job = self.store.unpack(row)
            policy = job['input'].get('autonomy', {})
            project = self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?', (job['project_id'],)).fetchone())
            bug = job['worker_id']=='DW-T02'
            delegated = policy.get('publish_bug') and project['bug_autopublish'] if bug else policy.get('team_workflow') and project['team_autonomy']
            read_only=project.get('github_mode','read_only')!='read_write'
            if read_only:
                delegated=(policy.get('publish_bug') or policy.get('team_workflow')) and project['team_autonomy']
            if not delegated or not project['auto_sync'] or policy.get('project_version') != project['version'] or not self.team.valid(db,project,row):
                return
            source = self.team.source(job)
            ci_source=job['input'].get('ci_source')
            artifact = db.execute('SELECT * FROM artifacts WHERE job_id=? ORDER BY version DESC LIMIT 1', (job_id,)).fetchone()
            if not artifact or json.loads(artifact['result'])['missing_information']:
                return
            if bug and source and not policy.get('publication_resolution') and not self._bug_requires_work(db, project, source):
                existing=db.execute('''SELECT id,state FROM deliveries WHERE project_id=? AND repo=? AND issue_number=? AND worker_id='DW-T02'
                    AND (state IN ('completed','confirmed','applying','requires_attention') OR attempts>0) ORDER BY created_at DESC LIMIT 1''',
                    (project['id'],project['repo'],source['number'])).fetchone()
                if existing['state']=='completed':
                    if self.source_reader and live_duplicate is None:
                        return  # The earlier effect completed between snapshots; verify next tick.
                    if self.source_reader and live_duplicate!=(project['repo'],content_fingerprint(source)):
                        message='Nguồn bug đã thay đổi hoặc đóng trước khi nối kết quả đã có. Chờ đồng bộ nguồn mới.'
                        db.execute("UPDATE jobs SET status='exception',error=?,due_at=NULL,updated_at=? WHERE id=?",(message,now(),job_id))
                        self.store.audit(db,project['id'],job_id,job['worker_id'],'source_conflict',{'message':message})
                        return
                    db.execute("UPDATE jobs SET status='completed',due_at=NULL,error='',updated_at=? WHERE id=?",(now(),job_id))
                    db.execute("UPDATE artifacts SET decision=COALESCE(decision,'delegated') WHERE id=?",(artifact['id'],))
                    self.team.finished(db,job_id)
                    self.store.audit(db,project['id'],job_id,job['worker_id'],'work_already_delivered',{'existing_delivery_id':existing['id'],'message':'Cùng nguồn bug đã được chuẩn hóa và bàn giao; đã nối kết quả hiện có.'})
                else:
                    message='Đang chờ đối soát thao tác chuẩn hóa cùng nguồn bug: '+existing['id']
                    if job['error']!=message:
                        db.execute('UPDATE jobs SET error=?,due_at=NULL WHERE id=?',(message,job_id))
                        self.store.audit(db,project['id'],job_id,job['worker_id'],'delivery_blocked',{'message':message})
                return
            result=json.loads(artifact['result'])
            route=self.team.choose(project,job,result,artifact['id'],human_approved=artifact['decision']=='approve')
            if not source and not (bug and ci_source) and route['kind']=='github':
                route.update(kind='person',target=job['validator'],reason='Công việc tổng hợp chưa gắn issue GitHub cụ thể. '+route['reason'])
            payload=self.team.payload(job,result,artifact['id'],route) if route['kind']=='dw' else {}
            effect='bug' if bug and source else 'ci_bug' if bug and ci_source else 'work' if source else 'local'
            if read_only:
                effect='local'
            db.execute('''INSERT OR IGNORE INTO deliveries(id,job_id,artifact_id,project_id,project_version,repo,issue_number,target_kind,target,report,expected_source,created_at,updated_at,business_fingerprint,worker_id,effect_kind,route,handoff_payload,creation_title)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (uid(),job_id,artifact['id'],project['id'],project['version'],project['repo'],source['number'] if source else 0,route['kind'],route['target'],result['markdown'],json.dumps(source or ci_source or {},ensure_ascii=False),now(),now(),content_fingerprint(source) if source else '',job['worker_id'],effect,json.dumps(route,ensure_ascii=False),json.dumps(payload,ensure_ascii=False),('Bug CI — '+self.team.provenance(job)['root_title'])[:250]))
            db.execute("UPDATE jobs SET status='awaiting_delivery',due_at=NULL,updated_at=? WHERE id=?", (now(), job_id))
            self.store.audit(db, project['id'], job_id, job['worker_id'], 'autonomous_delivery_queued', {'message':'Đang lưu kết quả và bàn giao nội bộ.' if read_only else 'Đang công bố kết quả và bàn giao theo phân công dự án.','target':route['target']})

    def prepare_waiting(self):
        with self.store.transaction() as db:
            ids = [row['id'] for row in db.execute("SELECT id FROM jobs WHERE status IN ('awaiting_review','approved')")]
        for job_id in ids:
            self.prepare(job_id)

    def _guard(self, db, delivery):
        project = self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?', (delivery['project_id'],)).fetchone())
        job = self.store.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (delivery['job_id'],)).fetchone())
        worker = db.execute('SELECT * FROM workers WHERE project_id=? AND id=?', (project['id'],job['worker_id'])).fetchone()
        if project.get('github_mode','read_only')!='read_write' and delivery['effect_kind']!='local':
            return 'read_only'
        if project['version'] != delivery['project_version'] or project['repo'] != delivery['repo'] or job['status'] != 'awaiting_delivery' or worker['version'] != job['role_version'] or not self.team.valid(db,project,job):
            return 'stale'
        permitted = project['bug_autopublish'] if delivery['effect_kind'] in ('bug','ci_bug') else project['team_autonomy']
        if not project['auto_sync'] or not permitted or worker['state'] != 'active':
            return 'paused'
        if job['input'].get('ci_source') and not project['actions']['enabled']:
            return 'paused'
        if delivery['target_kind'] == 'dw':
            target = db.execute('SELECT state FROM workers WHERE project_id=? AND id=?', (project['id'], delivery['target'])).fetchone()
            if not target or target['state'] != 'active':
                return 'target_not_ready'
        elif delivery['target_kind']=='person':
            target=db.execute('SELECT * FROM users WHERE id=?',(delivery['target'],)).fetchone()
            if not target:
                return 'target_not_ready'
            try:
                self.store.authorize(self.store.unpack(target),project['id'])
            except DomainError:
                return 'target_not_ready'
        return 'ready'

    def deliver(self):
        with self.store.transaction() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM deliveries WHERE state IN ('queued','applying','confirmed') AND (next_attempt_at IS NULL OR next_attempt_at<=?) ORDER BY created_at", (now(),))]
        for delivery in rows:
            with self.store.transaction() as db:
                condition = self._guard(db, delivery)
                if condition=='read_only':
                    if delivery['attempts'] or delivery['state'] in ('applying','confirmed') or delivery['result'] or delivery['creation_state']:
                        message='GitHub chỉ đọc; thao tác công bố cũ cần đối soát, không chuyển thành bàn giao local.'
                        db.execute("UPDATE deliveries SET state='requires_attention',last_error=?,updated_at=? WHERE id=?",(message,now(),delivery['id']))
                        db.execute("UPDATE jobs SET status='exception',error=?,updated_at=? WHERE id=? AND status='awaiting_delivery'",(message,now(),delivery['job_id']))
                        self.store.audit(db,delivery['project_id'],delivery['job_id'],delivery['worker_id'],'delivery_blocked',{'message':message})
                        continue
                    # An operation that never attempted a remote write can safely
                    # become an internal handoff; it never confirms GitHub state.
                    delivery['effect_kind']='local'
                    route=json.loads(delivery['route'])
                    if delivery['target_kind']=='github':
                        job=db.execute('SELECT validator FROM jobs WHERE id=?',(delivery['job_id'],)).fetchone()
                        delivery.update(target_kind='person',target=job['validator'])
                        route.update(kind='person',target=job['validator'],reason='GitHub chỉ đọc; bàn giao tới người phụ trách nội bộ.')
                    delivery['route']=json.dumps(route,ensure_ascii=False)
                    db.execute('UPDATE deliveries SET effect_kind=?,target_kind=?,target=?,route=? WHERE id=?',
                               ('local',delivery['target_kind'],delivery['target'],delivery['route'],delivery['id']))
                    condition=self._guard(db,delivery)
                if condition == 'stale':
                    state = 'requires_attention' if delivery['state'] in ('applying','confirmed') or delivery['attempts'] else 'cancelled'
                    db.execute('UPDATE deliveries SET state=?,updated_at=? WHERE id=?', (state,now(),delivery['id']))
                    if state == 'requires_attention':
                        self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'source_conflict', {'message':'Có thao tác hoặc bàn giao đã bắt đầu trước khi phân công thay đổi. Cần đối soát kết quả.'})
                    continue
                if condition == 'target_not_ready':
                    message = 'Cần bổ nhiệm hoặc tiếp tục ' + delivery['target'] + ' để nhận bàn giao.'
                    if delivery['last_error'] != message:
                        db.execute('UPDATE deliveries SET last_error=? WHERE id=?', (message,delivery['id']))
                        self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'delivery_blocked', {'message':message})
                    continue
                if condition != 'ready':
                    continue
                if delivery['state'] != 'confirmed':
                    db.execute("UPDATE deliveries SET state='applying',attempts=attempts+1,updated_at=? WHERE id=?", (now(),delivery['id']))
            try:
                if self.ci_guard:
                    with self.store.transaction() as db:
                        ci_job=self.store.unpack(db.execute('SELECT * FROM jobs WHERE id=?',(delivery['job_id'],)).fetchone())
                    self.ci_guard(ci_job,self.store.project(delivery['project_id']),live=True)
                if delivery['effect_kind']=='local':
                    self._before_write(delivery)
                    result={'url':'','publication':'local','body_applied':False,'assignee':delivery['target'],'operation_id':delivery['id']}
                    self._finish(delivery,result)
                    continue
                if delivery['effect_kind']=='ci_bug':
                    result=self.ci_writer.publish_bug(repo=delivery['repo'],title=delivery['creation_title'],report=delivery['report'],
                        source=json.loads(delivery['expected_source']),target_kind=delivery['target_kind'],target=delivery['target'],
                        operation_id=delivery['id'],creation_state=delivery['creation_state'],
                        record_intent=lambda state:self._creation_intent(delivery,state),before_write=lambda:self._before_write(delivery))
                    if not result.get('body_applied') or result.get('operation_id')!=delivery['id'] or str(result.get('assignee','')).casefold()!=delivery['target'].casefold():
                        raise RuntimeError('Chưa xác nhận được issue CI và người nhận bàn giao.')
                    with self.store.transaction() as db:
                        db.execute("UPDATE deliveries SET state='confirmed',creation_state='posting',result=?,issue_number=?,business_fingerprint=?,updated_at=? WHERE id=?",
                                   (json.dumps(result,ensure_ascii=False),result['number'],content_fingerprint(result['issue_source']),now(),delivery['id']))
                elif delivery['state'] == 'confirmed':
                    result = json.loads(delivery['result'])
                else:
                    arguments=dict(repo=delivery['repo'],number=delivery['issue_number'],report=delivery['report'],expected_source=json.loads(delivery['expected_source']),target_kind=delivery['target_kind'],target=delivery['target'],operation_id=delivery['id'],before_write=lambda:self._before_write(delivery))
                    if delivery['effect_kind']=='bug':
                        result=self.writer.publish_bug(**arguments)
                    elif delivery['effect_kind']=='work':
                        result=self.writer.publish_work(worker_id=delivery['worker_id'],**arguments)
                    else:
                        self._before_write(delivery)
                        result={'url':'','body_applied':True,'assignee':delivery['target'],'operation_id':delivery['id']}
                    actual_target = str(result.get('assignee',''))
                    target_matches = actual_target.casefold() == delivery['target'].casefold() if delivery['target_kind']=='github' else actual_target == delivery['target']
                    if not result.get('body_applied') or not target_matches or result.get('operation_id') != delivery['id']:
                        raise RuntimeError('Chưa xác nhận được công bố kết quả và người nhận bàn giao.')
                    with self.store.transaction() as db:
                        db.execute("UPDATE deliveries SET state='confirmed',result=?,updated_at=? WHERE id=?", (json.dumps(result,ensure_ascii=False),now(),delivery['id']))
                with self.store.transaction() as db:
                    db.execute('UPDATE deliveries SET finalize_attempts=finalize_attempts+1 WHERE id=?', (delivery['id'],))
                if delivery['effect_kind'] not in ('local','ci_bug') and self.source_reader:
                    current=self.source_reader(delivery['repo'],delivery['issue_number'])
                    if not current or content_fingerprint(current)!=delivery['business_fingerprint']:
                        raise SourceChanged('Nguồn công việc đã thay đổi hoặc đóng trước khi xác nhận bàn giao.')
                if delivery['effect_kind']=='ci_bug':
                    self._before_write(delivery)
                self._finish(delivery, result)
            except SourceChanged as error:
                with self.store.transaction() as db:
                    db.execute("UPDATE deliveries SET state='requires_attention',last_error=?,updated_at=? WHERE id=?", (str(error)[:1000],now(),delivery['id']))
                    db.execute("UPDATE jobs SET status='exception',error=?,updated_at=? WHERE id=? AND status='awaiting_delivery'", (str(error)[:1000],now(),delivery['job_id']))
                    job = db.execute('SELECT input FROM jobs WHERE id=?', (delivery['job_id'],)).fetchone()
                    payload = json.loads(job['input'])
                    payload.setdefault('autonomy', {})['publication_conflict'] = True
                    db.execute('UPDATE jobs SET input=? WHERE id=?', (json.dumps(payload,ensure_ascii=False),delivery['job_id']))
                    self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'source_conflict', {'message':'Nguồn công việc đã thay đổi trên GitHub. Đang chờ dữ liệu mới để xử lý lại.'})
            except DomainError as error:
                with self.store.transaction() as db:
                    state = 'requires_attention' if self._guard(db, delivery)=='stale' else 'applying'
                    db.execute('UPDATE deliveries SET state=?,last_error=?,updated_at=? WHERE id=?', (state,error.detail,now(),delivery['id']))
                    self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'delivery_blocked', {'message':error.detail})
            except Exception as error:
                self._failed(delivery, str(error))

    def _before_write(self, delivery):
        if delivery['effect_kind']=='local' and delivery['business_fingerprint'] and self.source_reader:
            source=self.source_reader(delivery['repo'],delivery['issue_number'])
            if not source or content_fingerprint(source)!=delivery['business_fingerprint']:
                raise SourceChanged('Nguồn công việc đã thay đổi hoặc đóng trước bàn giao local.')
        if self.ci_guard:
            with self.store.transaction() as db:
                ci_job=self.store.unpack(db.execute('SELECT * FROM jobs WHERE id=?',(delivery['job_id'],)).fetchone())
            self.ci_guard(ci_job,self.store.project(delivery['project_id']),live=True)
        with self.store.transaction() as db:
            condition = self._guard(db, delivery)
        if condition != 'ready':
            raise DomainError(409, 'Phân công hoặc quyền tác nghiệp đã thay đổi. Tạm dừng để đối soát bàn giao.')

    def _creation_intent(self, delivery, state):
        if state!='posting':
            raise ValueError('Trạng thái tạo issue CI không hợp lệ.')
        with self.store.transaction() as db:
            if self._guard(db,delivery)!='ready':
                raise DomainError(409,'Quyền công bố issue CI đã thay đổi.')
            changed=db.execute("UPDATE deliveries SET creation_state='posting',updated_at=? WHERE id=? AND creation_state='' AND state='applying'",
                               (now(),delivery['id'])).rowcount
            if changed!=1:
                raise DomainError(409,'Thao tác tạo issue CI đã có intent; chỉ được đối soát.')

    def resume_confirmed(self, actor, job_id, supplement):
        detail = self.store.detail(actor, job_id)
        self.store.authorize(actor, detail['job']['project_id'], ('owner','assigner'))
        with self.store.transaction() as db:
            pending=db.execute("SELECT * FROM deliveries WHERE job_id=? AND effect_kind='ci_bug' AND creation_state='posting' AND state NOT IN ('completed','cancelled') ORDER BY created_at DESC LIMIT 1",(job_id,)).fetchone()
            if pending:
                if not supplement.strip():
                    raise DomainError(422,'Ghi nội dung đối soát để tiếp tục cùng thao tác tạo issue CI.')
                db.execute("UPDATE jobs SET status='awaiting_delivery',error='' WHERE id=?",(job_id,))
                if self._guard(db,pending)!='ready':
                    raise DomainError(409,'Cần khôi phục phân công và nguồn CI trước khi đối soát thao tác đã gửi.')
                db.execute("UPDATE deliveries SET state=?,attempts=0,finalize_attempts=0,next_attempt_at=NULL,last_error='' WHERE id=?",
                           ('confirmed' if pending['result'] else 'queued',pending['id']))
                self.store.audit(db,pending['project_id'],job_id,actor['id'],'work_retried',{'operation_id':pending['id'],'message':'Tiếp tục đối soát cùng thao tác tạo issue CI.'})
                return True
            delivery = db.execute("SELECT * FROM deliveries WHERE job_id=? AND state='requires_attention' AND result IS NOT NULL ORDER BY created_at DESC LIMIT 1", (job_id,)).fetchone()
            if not delivery:
                return False
            if not supplement.strip():
                raise DomainError(422, 'Ghi nội dung đối soát để tiếp tục bàn giao đã được GitHub xác nhận.')
            db.execute("UPDATE jobs SET status='awaiting_delivery',error='' WHERE id=?", (job_id,))
            if self._guard(db, delivery) != 'ready':
                raise DomainError(409, 'Cần khôi phục đúng phân công và dự án của thao tác đã gửi để tiếp tục đối soát.')
            db.execute("UPDATE deliveries SET state='confirmed',finalize_attempts=0,next_attempt_at=NULL,last_error='' WHERE id=?", (delivery['id'],))
            self.store.audit(db, delivery['project_id'], job_id, actor['id'], 'work_retried', {'supplement':supplement, 'operation_id':delivery['id'], 'message':'Tiếp tục bàn giao đã được xác nhận trên GitHub.'})
        return True

    def _finish(self, delivery, result):
        with self.store.transaction() as db:
            condition = self._guard(db, delivery)
            if condition != 'ready':
                if condition == 'stale':
                    message='Phân công đã thay đổi trong khi bàn giao kết quả. Cần đối soát thao tác đã bắt đầu.'
                    db.execute("UPDATE deliveries SET state='requires_attention',last_error=? WHERE id=?", (message,delivery['id']))
                    self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'source_conflict', {'message':message})
                return
            followup_id = None
            job=self.store.unpack(db.execute('SELECT * FROM jobs WHERE id=?',(delivery['job_id'],)).fetchone())
            route=json.loads(delivery['route'])
            if delivery['target_kind'] == 'dw':
                payload=json.loads(delivery['handoff_payload'])
                if not payload:  # Upgrade an existing Bug Writer operation in place.
                    result_artifact=json.loads(db.execute('SELECT result FROM artifacts WHERE id=?',(delivery['artifact_id'],)).fetchone()['result'])
                    project=self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?',(delivery['project_id'],)).fetchone())
                    route=self.team.choose(project,job,result_artifact,delivery['artifact_id'])
                    route.update(kind='dw',target=delivery['target'],task_kind='triage')
                    payload=self.team.payload(job,result_artifact,delivery['artifact_id'],route)
                if delivery['effect_kind']=='ci_bug':
                    source=result['issue_source']
                    payload['collaboration']['root_source']=source
                    payload.update(number=source['number'],url=source['url'],source_url=source['url'])
                if route.get('resume_automation_job_id'):
                    followup_id = self._resume_automation(db, delivery, job, route)
                else:
                    followup = self.store.enqueue_in_transaction(db, delivery['project_id'], delivery['target'], payload['title'], payload, 'handoff', 'team-delivery:' + delivery['id'], delivery['artifact_id'], payload.get('source_url') or job['source_url'], job['worker_id'], expected_version=delivery['project_version'])
                    followup_id = followup['id']
            db.execute("UPDATE jobs SET status='completed',error='',updated_at=? WHERE id=?", (now(),delivery['job_id']))
            db.execute("UPDATE artifacts SET decision=COALESCE(decision,'delegated') WHERE id=?", (delivery['artifact_id'],))
            db.execute("UPDATE deliveries SET state='completed',result=?,last_error='',updated_at=? WHERE id=?", (json.dumps(result,ensure_ascii=False),now(),delivery['id']))
            self.team.record(db,delivery,job,followup_id,route)
            if route.get('resume_automation_job_id'):
                # A02's feedback has been accepted by the original operation;
                # do not create an ancestor dependency cycle in open receipts.
                db.execute("UPDATE handoffs SET status='returned',accepted_at=?,completed_at=? WHERE id=?",
                           (now(),now(),delivery['id']))
            self.team.finished(db,job['id'])
            self.store.audit(db, delivery['project_id'], delivery['job_id'], job['worker_id'], 'autonomous_handoff_completed' if job['worker_id']=='DW-T02' else 'team_handoff_completed', {'target_kind':delivery['target_kind'], 'target':delivery['target'], 'followup_job_id':followup_id, 'url':result['url'], 'message':job['worker_id']+' đã hoàn tất phần việc và bàn giao cho ' + delivery['target'] + '.'})

    def _resume_automation(self, db, delivery, analyst, route):
        """Accept bounded A02 feedback against the persisted local or PR checkpoint."""
        original=db.execute('SELECT * FROM jobs WHERE id=? AND project_id=?',
                            (route['resume_automation_job_id'],delivery['project_id'])).fetchone()
        run=db.execute('SELECT * FROM automation_runs WHERE job_id=?',(route['resume_automation_job_id'],)).fetchone()
        project=self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?',(delivery['project_id'],)).fetchone())
        expected=analyst['input'].get('automation_execution') or {}
        if not original or not run:
            raise SourceChanged('Không tìm thấy lần thực thi A01 gốc; không tạo PR thay thế.')
        state=json.loads(run['state'])
        payload=json.loads(original['input'])
        appointment=db.execute('SELECT * FROM workers WHERE project_id=? AND id=?',
                               (delivery['project_id'],'DW-A01')).fetchone()
        rounds=db.execute("SELECT COUNT(*) FROM automation_feedback WHERE job_id=? AND reviewer='DW-A02'",
                          (original['id'],)).fetchone()[0]
        prior=payload.get('automation_analysis_round',0)
        matches=all(state.get(key)==expected.get(key) for key in
                    ('pr_number','pr_url','branch','commit_sha','revision_round','test_status'))
        remote_checkpoint=(project.get('github_mode','read_only')=='read_write' and run['phase']=='published')
        local_checkpoint=(project.get('github_mode','read_only')!='read_write'
                          and run['phase']=='local_completed' and expected.get('phase')=='local_completed'
                          and state.get('publication')=='local' and expected.get('publication')=='local'
                          and not run['remote_effect'] and not state.get('pr_url') and not state.get('pr_number')
                          and not any(state.get('publication_attempts',{}).values())
                          and state.get('branch') and state.get('commit_sha'))
        if (analyst['worker_id']!='DW-A02' or analyst['input'].get('origin_job_id')!=original['id']
                or original['worker_id']!='DW-A01' or original['status']!='completed'
                or not (remote_checkpoint or local_checkpoint) or state.get('test_status') not in ('failed','timeout')
                or run['repo']!=project['repo'] or expected.get('repo')!=run['repo'] or run['project_version']!=project['version']
                or not appointment or appointment['state']!='active' or original['role_version']!=appointment['version']
                or payload.get('project_version')!=project['version'] or not project['automation']['enabled']
                or not matches or type(prior) is not int or not 0<=prior<self.team.MAX_AUTOMATION_ANALYSES
                or rounds>=self.team.MAX_AUTOMATION_ANALYSES or route.get('automation_analysis_round')!=prior+1
                or not self.team.valid(db,project,original)):
            raise SourceChanged('Checkpoint PR, nguồn, phân công hoặc giới hạn sửa A01 đã thay đổi; giữ nguyên PR để người phụ trách đối soát.')
        artifact=db.execute('SELECT result FROM artifacts WHERE id=? AND job_id=?',
                            (delivery['artifact_id'],analyst['id'])).fetchone()
        analysis=json.loads(artifact['result'])
        note=redact('A02 feedback từ job '+analyst['id']+' / artifact '+delivery['artifact_id']+
                    '\nCheckpoint: '+(state['pr_url'] or 'local')+'\nCommit được phân tích: '+state['commit_sha']+
                    '\n'+analysis['markdown']+'\nKết luận: '+analysis.get('team_decision',{}).get('reason','')+
                    '\nBằng chứng: '+'; '.join(analysis['evidence']))[:18000]
        db.execute('INSERT INTO automation_feedback(id,job_id,receipt_id,reviewer,note,created_at) VALUES(?,?,?,?,?,?)',
                   (uid(),original['id'],delivery['id'],'DW-A02',note,now()))
        payload['automation_analysis_round']=prior+1
        payload.setdefault('autonomy',{}).pop('pr_review_feedback_id',None)
        db.execute("UPDATE jobs SET input=?,status='queued',claim_token=NULL,feedback=?,error='',due_at=NULL,retry_at=NULL,auto_failures=0,updated_at=? WHERE id=?",
                   (json.dumps(payload,ensure_ascii=False),note,now(),original['id']))
        self.store.audit(db,project['id'],original['id'],'DW-A02','automation_analysis_accepted',
                         {'analysis_job_id':analyst['id'],'analysis_artifact_id':delivery['artifact_id'],
                          'round':prior+1,'pr_url':state['pr_url'],
                          'message':'A01 đã nhận phân tích A02 và sẽ sửa trên cùng checkpoint, giữ nguyên job.'})
        return original['id']

    def _failed(self, delivery, message):
        with self.store.transaction() as db:
            current = db.execute('SELECT * FROM deliveries WHERE id=?', (delivery['id'],)).fetchone()
            confirmed = current['state'] == 'confirmed'
            exhausted = current['finalize_attempts'] >= 3 if confirmed else current['attempts'] >= 3
            retry_at = (datetime.now(timezone.utc)+timedelta(seconds=30 * 4 ** max(0,current['attempts']-1))).isoformat()
            state = ('requires_attention' if confirmed else 'failed') if exhausted else ('confirmed' if confirmed else 'queued')
            db.execute('UPDATE deliveries SET state=?,next_attempt_at=?,last_error=?,updated_at=? WHERE id=?', (state,retry_at,message[:1000],now(),delivery['id']))
            if exhausted:
                db.execute("UPDATE jobs SET status='exception',error=?,updated_at=? WHERE id=? AND status='awaiting_delivery'", (message[:1000],now(),delivery['job_id']))
            if current['last_error'] != message[:1000] or exhausted:
                self.store.audit(db, delivery['project_id'], delivery['job_id'], delivery['worker_id'], 'delivery_failed', {'message':message[:1000], 'will_retry':not exhausted})

    def duties(self, project, workers):
        if not project['auto_sync'] or not project['repo']:
            return
        with self.store.transaction() as db:
            observation_rows = db.execute('SELECT source_key,payload FROM observations WHERE project_id=? ORDER BY last_seen DESC', (project['id'],)).fetchall()
        observations = [json.loads(row['payload']) for row in observation_rows if row['source_key'].startswith(project['repo']+'#')]
        source_version = digest(json.dumps(sorted(content_fingerprint(issue) for issue in observations)))
        total_issues = len(observations)
        observations = observations[:100]
        summaries = [{'number':issue['number'],'title':issue['title'],'body':issue['body'][:1200],'labels':issue['labels'],'url':issue['url']} for issue in observations]
        day = workday()
        calendar_day = datetime.fromisoformat(day).date()
        from app.work_cases import WorkCases
        work_status=WorkCases(self.store).summary(project['id'])
        periods = {'DW-L01':day, 'DW-M01':f'{calendar_day.isocalendar().year}-W{calendar_day.isocalendar().week:02}', 'DW-P01':day}
        for worker_id, period in periods.items():
            if workers[worker_id]['state'] != 'active':
                continue
            title = ('Theo dõi cam kết và báo cáo PM ngày '+day if worker_id=='DW-P01' else 'Báo cáo kiểm thử ngày ' + day if worker_id=='DW-L01' else 'Rà soát chiến lược kiểm thử tuần ' + period)
            payload = {'title':title,'body':'Trách nhiệm định kỳ của dự án. Tổng hợp đúng dữ liệu backlog và công việc hiện có, nêu vướng mắc và phần cần team phản hồi.','issues':summaries,'total_open_issues':total_issues,'included_issues':len(summaries),'as_of':project['last_successful_sync'],'source_kind':'schedule','autonomy':{'background_only':True,'team_workflow':True,'project_version':project['version']}}
            version = digest(json.dumps([period,project['version'],workers[worker_id]['version'],source_version]))
            payload['work_status']=work_status
            if worker_id in ('DW-P01','DW-M01'): version=digest(version+json.dumps(work_status,sort_keys=True))
            self.store.enqueue(project['id'], worker_id, title, payload, 'schedule', worker_id + ':' + period, version, '', 'scheduler', expected_version=project['version'], expected_worker_version=workers[worker_id]['version'])

    def approved_handoffs(self, project, workers):
        from app.frameworks import framework_notes
        if not project['auto_sync'] or not (project['automation']['enabled'] or framework_notes(project)) or workers['DW-A01']['state'] != 'active':
            return
        with self.store.transaction() as db:
            rows = db.execute("""SELECT j.*,a.id AS artifact_id,a.result FROM jobs j JOIN artifacts a ON a.job_id=j.id
                WHERE j.project_id=? AND j.worker_id='DW-T01' AND j.status IN ('approved','completed') AND a.decision='approve'
                AND a.version=(SELECT MAX(version) FROM artifacts WHERE job_id=j.id)""", (project['id'],)).fetchall()
            for row in rows:
                if project['team_autonomy'] and json.loads(row['input']).get('autonomy',{}).get('team_workflow'):
                    continue  # The durable team delivery owns this exact approved artifact.
                if not self._origin_valid(db, project, row):
                    continue
                payload = {'title':'Automation cho ' + row['title'],'body':json.loads(row['result'])['markdown'],'approved_testcase':True,'testcase_approval':{'kind':'human_review','testcase_job_id':row['id'],'testcase_artifact_id':row['artifact_id']},'origin_job_id':row['id'],'origin_artifact_id':row['artifact_id'],'source_kind':'handoff','autonomy':{'background_only':True,'team_workflow':True,'project_version':project['version']}}
                self.store.enqueue_in_transaction(db, project['id'], 'DW-A01', payload['title'], payload, 'handoff', 'test-design:' + row['id'], row['artifact_id'] + ':' + str(workers['DW-A01']['version']), row['source_url'], 'DW-T01', expected_version=project['version'])

    @staticmethod
    def _origin_valid(db, project, origin):
        payload = json.loads(origin['input'])
        if payload.get('project_version') != project['version'] or origin['status'] not in ('approved','completed'):
            return False
        latest = db.execute('SELECT id FROM jobs WHERE project_id=? AND worker_id=? AND source_kind=? AND source_key=? ORDER BY created_at DESC LIMIT 1',
                            (project['id'],origin['worker_id'],origin['source_kind'],origin['source_key'])).fetchone()
        if not latest or latest['id'] != origin['id']:
            return False
        if origin['source_kind'] == 'github':
            observation = db.execute('SELECT fingerprint FROM observations WHERE project_id=? AND source_key=?', (project['id'],origin['source_key'])).fetchone()
            return bool(observation and observation['fingerprint']==content_fingerprint(payload))
        return True

    def invalidate_handoffs(self, project):
        with self.store.transaction() as db:
            self.store.check_binding(db, project['id'], project['version'])
            rows = db.execute("SELECT * FROM jobs WHERE project_id=? AND source_kind='handoff' AND status NOT IN ('completed','rejected','superseded','cancelled')", (project['id'],)).fetchall()
            for row in rows:
                payload = json.loads(row['input'])
                origin = db.execute('SELECT * FROM jobs WHERE id=? AND project_id=?', (payload.get('origin_job_id'),project['id'])).fetchone()
                if not origin or not self.team.valid(db, project, row):
                    db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE id=?", (now(),row['id']))
                    self.store.audit(db, project['id'], row['id'], 'monitor', 'source_snapshot_changed')
