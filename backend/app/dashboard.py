"""Project-scoped dashboard projection over persisted employee work."""

import json

from app.connectors import redact
from app.employees import ACTIVE_WORK
from app.store import now
from app.work_cases import WorkCases


CASE_LIMIT = 100
ACTIVITY_LIMIT = 30
OPEN_CASES = {'open', 'working', 'waiting_human', 'blocked', 'awaiting_verification'}
HUMAN_CASES = {'waiting_human', 'blocked', 'awaiting_verification'}


def clean(value):
    """Apply the same credential redaction to case feedback and evidence."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def can_respond(actor, case, appointment):
    if not set(actor['roles']).intersection({'owner', 'assigner', 'validator'}):
        return False
    responsible = {case['owner'], case['assignee']}
    if appointment:
        responsible.add(appointment['business_owner'])
        if appointment['job_validator'] in (appointment['principal'], appointment['backup_validator']):
            responsible.add(appointment['job_validator'])
    return actor['id'] in responsible


def snapshot(runtime, actor, project_id=None, *, ui_demo=False):
    store = runtime.store
    if project_id:
        store.project(project_id, actor)
    projects = store.projects(actor)
    selected = [item for item in projects if not project_id or item['id'] == project_id]
    identifiers = [project['id'] for project in selected]
    names = {project['id']: project['name'] for project in selected}
    placeholders = ','.join('?' for _ in identifiers)
    case_counts = {}
    job_counts = []
    case_rows = []
    activity = []
    assignments = []
    with store.transaction() as db:
        for identifier in identifiers:
            WorkCases.reconcile_in_transaction(store, db, identifier)
        profiles = [dict(row) for row in db.execute('SELECT id,name,job_title,mission FROM employees ORDER BY id')]
        if identifiers:
            case_filter = f"c.project_id IN ({placeholders}) AND c.merged_into='' AND r.source_kind NOT IN ('sample','meeting_turn')"
            case_counts = dict(db.execute(f'''SELECT c.state,COUNT(*) FROM work_cases c
                JOIN jobs r ON r.id=c.root_job_id WHERE {case_filter} GROUP BY c.state''', identifiers))
            case_rows = [dict(row) for row in db.execute(f'''SELECT c.*,r.source_url,j.worker_id AS current_worker_id,
                j.validator AS job_validator,w.validator AS principal,w.backup_validator,w.business_owner
                FROM work_cases c JOIN jobs r ON r.id=c.root_job_id
                LEFT JOIN jobs j ON j.id=c.current_job_id AND j.project_id=c.project_id
                LEFT JOIN workers w ON w.project_id=c.project_id AND w.id=j.worker_id
                WHERE {case_filter} ORDER BY CASE c.state WHEN 'blocked' THEN 0 WHEN 'waiting_human' THEN 1
                WHEN 'awaiting_verification' THEN 2 WHEN 'working' THEN 3 WHEN 'open' THEN 3 ELSE 4 END,
                c.updated_at DESC,c.id LIMIT ?''', [*identifiers, CASE_LIMIT])]
            job_counts = [dict(row) for row in db.execute(f'''SELECT worker_id,status,COUNT(*) AS count
                FROM jobs WHERE project_id IN ({placeholders}) AND source_kind NOT IN ('sample','meeting_turn')
                GROUP BY worker_id,status''', identifiers)]
            assignments = [dict(row) for row in db.execute(f'''SELECT project_id,id,state FROM workers
                WHERE project_id IN ({placeholders}) AND state!='draft' ORDER BY project_id,id''', identifiers)]
            events = db.execute(f'''SELECT a.id,a.project_id,a.job_id,a.actor,a.action,a.detail,a.created_at
                FROM audit a LEFT JOIN jobs j ON j.id=a.job_id AND j.project_id=a.project_id
                WHERE a.project_id IN ({placeholders}) AND (a.job_id IS NULL OR j.source_kind NOT IN ('sample','meeting_turn'))
                ORDER BY a.id DESC LIMIT ?''', [*identifiers, ACTIVITY_LIMIT])
            for row in events:
                item = dict(row)
                detail = json.loads(item['detail'])
                # Never copy arbitrary source payloads, command output or auth data.
                item['detail'] = {key: redact(str(detail[key]))[:500] for key in
                                  ('message', 'case_id', 'worker_id', 'state') if key in detail}
                activity.append(item)

    cases = []
    for row in case_rows:
        item = {key: row[key] for key in ('id','project_id','title','state','owner','assignee',
            'current_job_id','revision','blocker','updated_at','source_url','current_worker_id')}
        item['can_verify'] = row['state'] == 'awaiting_verification' and can_respond(actor, row, row)
        item['can_reopen'] = row['state'] == 'verified' and can_respond(actor, row, row)
        cases.append(clean(item))

    employees = []
    for profile in profiles:
        employee_jobs = [item for item in job_counts if item['worker_id'] == profile['id']]
        assigned = [item for item in assignments if item['id'] == profile['id']]
        working = sum(item['count'] for item in employee_jobs if item['status'] in {'running','awaiting_delivery'})
        waiting = sum(item['count'] for item in employee_jobs if item['status'] in {'awaiting_review','needs_input','approved','exception'})
        active = any(item['state'] == 'active' for item in assigned)
        state = 'working' if working else 'waiting' if waiting else 'available' if active else 'onboarding'
        employees.append({**clean(profile), 'state':state,
            'assignments':[{'project_id':item['project_id'],'project_name':names[item['project_id']],
                            'state':item['state']} for item in assigned],
            'metrics':{'open':sum(item['count'] for item in employee_jobs if item['status'] in ACTIVE_WORK),
                       'working':working,'waiting':waiting,
                       'completed':sum(item['count'] for item in employee_jobs if item['status'] == 'completed')}})

    mail_mode = runtime.notifications.config.mode
    return {'projects':[{key:project[key] for key in ('id','name','repo','auto_sync','last_sync','last_error')}
                        for project in projects],
        'selected_project_id':project_id, 'updated_at':now(),
        'summary':{'open_cases':sum(case_counts.get(state, 0) for state in OPEN_CASES),
                   'working_cases':sum(case_counts.get(state, 0) for state in {'open','working'}),
                   'awaiting_human':sum(case_counts.get(state, 0) for state in HUMAN_CASES),
                   'verified_cases':case_counts.get('verified', 0),
                   'active_employees':len({item['id'] for item in assignments if item['state'] == 'active'}),
                   'total_jobs':sum(item['count'] for item in job_counts),
                   'completed_jobs':sum(item['count'] for item in job_counts if item['status'] == 'completed')},
        'cases':cases,'employees':employees,'activity':activity,
        'mode':{'ui_demo':ui_demo,'mail_enabled':mail_mode in {'gmail','gmail_mcp'},'mail_mode':mail_mode}}
