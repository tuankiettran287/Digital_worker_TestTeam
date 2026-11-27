"""Stable employee identities, project appointments, daily plans and reviewed experience."""

import json
from datetime import datetime, timedelta, timezone

from app.roles import WORKERS, skill_info
from app.store import DomainError, now

ACTIVE_WORK = {'queued', 'running', 'awaiting_review', 'awaiting_delivery', 'needs_input', 'approved', 'exception'}


def workday():
    return datetime.now(timezone(timedelta(hours=7))).date().isoformat()


class EmployeeOffice:
    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS employees (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, job_title TEXT NOT NULL,
                    mission TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS employee_days (
                    employee_id TEXT NOT NULL, project_id TEXT NOT NULL, day TEXT NOT NULL,
                    plan TEXT NOT NULL, planned_by TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY(employee_id,project_id,day));
            ''')
            for employee_id, role in WORKERS.items():
                db.execute('INSERT OR IGNORE INTO employees(id,name,job_title,mission) VALUES(?,?,?,?)',
                           (employee_id, employee_id, role['name'], role['description']))
                db.execute('UPDATE employees SET job_title=? WHERE id=?', (role['name'], employee_id))
                if employee_id=='DW-A01':
                    db.execute('''UPDATE employees SET mission=?,version=version+1 WHERE id=? AND mission IN (?,?)''',
                               (role['description'],employee_id,'Soạn nháp kịch bản và đề xuất locator để người phụ trách duyệt.',
                                'Soạn script theo framework từ test đã review hoặc bằng chứng bảo trì và bàn giao Validator.'))

    def list(self, actor):
        return [self.detail(actor, employee_id) for employee_id in WORKERS]

    def detail(self, actor, employee_id):
        with self.store.transaction() as db:
            employee = self.store.unpack(db.execute('SELECT * FROM employees WHERE id=?', (employee_id,)).fetchone())
        projects = self.store.projects(actor)
        assignments = []
        jobs = []
        history = []
        feedback = []
        knowledge = []
        plans = []
        for project in projects:
            appointment = next(item for item in self.store.workers(actor, project['id']) if item['id'] == employee_id)
            if appointment['state'] == 'draft':
                continue
            assignments.append({**appointment, 'project_name': project['name']})
            project_jobs = [item for item in self.store.jobs(actor, project['id'])
                            if item['worker_id'] == employee_id and item['source_kind'] != 'meeting_turn']
            jobs.extend({**item, 'project_name': project['name']} for item in project_jobs)
            with self.store.transaction() as db:
                feedback.extend({**dict(row), 'project_name': project['name']} for row in db.execute('''SELECT r.decision,r.reason,r.created_at FROM reviews r JOIN jobs j ON j.id=r.job_id
                    WHERE j.project_id=? AND j.worker_id=? AND j.source_kind!='meeting_turn' ORDER BY r.created_at DESC LIMIT 8''', (project['id'], employee_id)))
                knowledge.extend({'summary': json.loads(row['result'])['summary'][:1500], 'created_at': row['created_at'], 'project_name': project['name'], 'project_id': project['id'], 'artifact_id': row['id']}
                                 for row in db.execute("""SELECT a.id,a.result,a.created_at FROM artifacts a JOIN jobs j ON j.id=a.job_id
                                    WHERE j.project_id=? AND j.worker_id=? AND j.source_kind!='meeting_turn' AND a.decision='approve' AND j.status IN ('approved','completed') ORDER BY a.created_at DESC LIMIT 5""", (project['id'], employee_id)))
                history.extend({**dict(row), 'project_name': project['name']} for row in db.execute('''SELECT a.action,a.created_at FROM audit a LEFT JOIN jobs j ON j.id=a.job_id
                    WHERE a.project_id=? AND (j.worker_id=? OR json_extract(a.detail,'$.worker_id')=?)
                    AND (j.id IS NULL OR j.source_kind!='meeting_turn') ORDER BY a.id DESC LIMIT 12''', (project['id'], employee_id, employee_id)))
                day = db.execute('SELECT * FROM employee_days WHERE employee_id=? AND project_id=? ORDER BY day DESC LIMIT 1', (employee_id, project['id'])).fetchone()
                if day:
                    plans.append(dict(day))
        open_jobs = [item for item in jobs if item['status'] in ACTIVE_WORK]
        open_jobs.sort(key=lambda item: (item['status'] != 'running', item['due_at'] or '9999', item['created_at']))
        commitments = [self.commitment(item) for item in open_jobs]
        working = sum(item['status'] in ('running','awaiting_delivery') for item in jobs)
        waiting = sum(item['status'] in ('awaiting_review', 'needs_input', 'approved', 'exception') for item in jobs)
        state = 'onboarding'
        if assignments:
            state = 'working' if working else ('waiting' if waiting else 'available')
        latest_plan = None
        if plans:
            day = max(plan['day'] for plan in plans)
            by_id = {item['id']: self.commitment(item) for item in jobs}
            planned = [by_id[job_id] for plan in plans if plan['day'] == day for job_id in json.loads(plan['plan']) if job_id in by_id]
            latest_plan = {'day': day, 'commitments': planned, 'summary': f'{len(planned)} công việc đã ghi vào kế hoạch, có người nhận bàn giao theo dự án.'}
        return {**employee, 'skill': skill_info(employee_id), 'state': state, 'assignments': assignments, 'commitments': commitments,
                'metrics': {'open': len(open_jobs), 'working': working, 'waiting': waiting, 'completed': sum(item['status'] == 'completed' for item in jobs), 'review_minutes': sum(item['review_minutes'] for item in jobs)},
                'recent_feedback': sorted(feedback, key=lambda item: item['created_at'], reverse=True)[:8],
                'approved_knowledge': sorted(knowledge, key=lambda item: item['created_at'], reverse=True)[:8],
                'history': sorted(history, key=lambda item: item['created_at'], reverse=True)[:20],
                'latest_plan': latest_plan, 'can_edit_profile': 'owner' in actor['roles'] and '*' in actor['projects']}

    @staticmethod
    def commitment(job):
        return {'job_id': job['id'], 'title': job['title'], 'project_id': job['project_id'], 'project_name': job['project_name'], 'status': job['status'], 'due_at': job['due_at']}

    def update(self, actor, employee_id, values):
        if 'owner' not in actor['roles'] or '*' not in actor['projects']:
            raise DomainError(403, 'Hồ sơ nhân viên dùng chung cần Business Owner có phạm vi toàn đội.')
        with self.store.transaction() as db:
            if not db.execute('SELECT 1 FROM employees WHERE id=?', (employee_id,)).fetchone():
                raise DomainError(404, 'Không tìm thấy nhân viên số.')
            db.execute('UPDATE employees SET name=?,mission=?,version=version+1 WHERE id=?', (values['name'], values['mission'], employee_id))
        return self.detail(actor, employee_id)

    def plan(self, actor, employee_id):
        if not set(actor['roles']).intersection({'owner', 'assigner'}):
            raise DomainError(403, 'Work Assigner hoặc Business Owner điều phối kế hoạch ngày.')
        employee = self.detail(actor, employee_id)
        day = workday()
        for assignment in employee['assignments']:
            project_id = assignment['project_id']
            selected = [item['job_id'] for item in employee['commitments'] if item['project_id'] == project_id]
            with self.store.transaction() as db:
                previous = db.execute('SELECT plan FROM employee_days WHERE employee_id=? AND project_id=? AND day=?', (employee_id, project_id, day)).fetchone()
                existing = json.loads(previous['plan']) if previous else []
                selected = list(dict.fromkeys([*existing, *selected]))
                if not previous or selected != existing:
                    db.execute('INSERT OR REPLACE INTO employee_days VALUES(?,?,?,?,?,?)', (employee_id, project_id, day, json.dumps(selected), actor['id'], now()))
                    self.store.audit(db, project_id, None, actor['id'], 'day_plan_recorded', {'worker_id': employee_id, 'day': day, 'jobs': selected})
        return self.detail(actor, employee_id)['latest_plan'] or {'day': day, 'commitments': [], 'summary': 'Chưa có công việc được giao trong phạm vi dự án.'}

    def context(self, job):
        actor = {'id': job['worker_id'], 'roles': ['assigner'], 'projects': [job['project_id']]}
        plan = self.plan(actor, job['worker_id'])
        employee = self.detail(actor, job['worker_id'])
        assignment = next(item for item in employee['assignments'] if item['project_id'] == job['project_id'])
        project = self.store.project(job['project_id'])
        delegated = job['worker_id']=='DW-T02' and job['source_kind']=='github' and job['input'].get('autonomy',{}).get('publish_bug') and project['auto_sync'] and project['bug_autopublish'] and job['input'].get('project_version')==project['version']
        team_delegated = job['input'].get('autonomy',{}).get('team_workflow') and project['auto_sync'] and project['team_autonomy'] and job['input'].get('project_version')==project['version']
        if job['worker_id']=='DW-T02' and job['source_kind']=='handoff':
            delegated = bool(team_delegated and project['bug_autopublish'] and job['input'].get('autonomy',{}).get('publish_bug'))
        repository_work=job['worker_id']=='DW-A01' and job['source_kind']!='sample' and project['automation']['enabled'] and (job['source_kind']=='manual' or team_delegated)
        read_only = project.get('github_mode', 'read_only') != 'read_write'
        actions = ['read_assigned_repository','edit_automation_files','run_project_checks','push_worker_branch','open_pull_request','handoff_execution_evidence'] if repository_work else ['normalize_bug_on_github','handoff_bug'] if delegated else ['publish_work_result','handoff_to_colleague_or_person'] if team_delegated else []
        if read_only:
            actions = ['read_assigned_repository','edit_automation_files','run_project_checks','save_testing_reports','handoff_in_workspace'] if repository_work else ['save_testing_reports','handoff_in_workspace'] if delegated or team_delegated else []
        return {'employee_id': employee['id'], 'name': employee['name'], 'mission': employee['mission'], 'profile_version': employee['version'],
                'project_id': job['project_id'], 'github_mode': project.get('github_mode', 'read_only'),
                'testing_framework': {key:project.get('framework_profile',{}).get(key) for key in ('commit','status','suites')},
                'business_owner': assignment['business_owner'], 'work_assigner': assignment['work_assigner'],
                'validator': job['validator'], 'primary_validator': assignment['validator'], 'technical_owner': assignment['technical_owner'], 'authority': 'delegated_repository_execution' if repository_work else 'delegated_bug_workflow' if delegated else 'delegated_team_workflow' if team_delegated else 'A1',
                'today_plan': plan, 'approved_knowledge': employee['approved_knowledge'], 'review_feedback': employee['recent_feedback'],
                'skill': employee['skill'],
                'delegated_actions': actions,
                'handoff_route':project['handoff_routes'].get(job['worker_id'],{'kind':'auto','target':''}),
                'working_agreement': 'Chủ động thực hiện phần việc thuộc chức trách và báo vướng mắc tới người giao việc. Dùng kinh nghiệm đã duyệt trong đúng dự án làm ngữ cảnh. Truy vết kết luận tới nguồn hiện tại. Bàn giao theo phân công và quyền tác nghiệp của dự án. Runtime thực hiện các hành động đã được ủy quyền, ghi nhận kết quả và thông báo cho người phụ trách.' +
                    (' GitHub chỉ đọc; thao tác code/test chỉ ở checkout local. testcase_approval.kind=work_assigner_confirmation do controller ghi nhận cùng actor_id/at là xác nhận duyệt nội bộ hợp lệ cho test case thực tế được cung cấp; không yêu cầu thêm nhãn GitHub hoặc mã peer review cho cơ chế này.' if read_only else '')}
