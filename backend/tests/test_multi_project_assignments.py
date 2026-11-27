"""Batch appointments are atomic, scoped and safe to replay."""

import threading

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.runtime import Runtime
from app.store import DomainError, Store


ROLES = ['owner', 'assigner', 'validator', 'technical']
PEOPLE = ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')


@pytest.fixture
def workbench(tmp_path):
    from app.assignments import register_routes

    store = Store(tmp_path / 'appointments.sqlite3')
    store.add_user('admin', 'Administrator', ROLES, ['*'], 'admin-token')
    actor = store.authenticate('admin-token')
    projects = [store.create_project(actor, {
        'name': name, 'repo': repo, 'framework_notes': framework, 'auto_sync': False,
    }) for name, repo, framework in (
        ('Web checkout', 'business/web', 'Playwright with TypeScript'),
        ('Mobile checkout', 'business/mobile', 'Appium with Python'),
    )]
    runtime = Runtime(store, github=object())
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse({'detail': error.detail}, status_code=error.status)

    def current_user(request: Request):
        return store.authenticate(request.headers.get('authorization', '').removeprefix('Bearer '))

    register_routes(app, store, runtime, current_user)
    with TestClient(app, headers={'authorization': 'Bearer admin-token'}) as client:
        yield client, store, runtime, actor, projects


def batch(projects, workers=('DW-T01',), **appointment):
    return {'project_ids': [project['id'] for project in projects], 'worker_ids': list(workers),
            'appointment': {**dict.fromkeys(PEOPLE, 'admin'), 'sla_hours': 4, **appointment}}


def persisted(store):
    with store.transaction() as db:
        return {table: [dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid')]
                for table in ('workers', 'jobs', 'audit')}


def enqueue(store, actor, project, worker='DW-T01', kind='manual', key='requirement'):
    return store.enqueue(project['id'], worker, 'Checkout requirement',
                         {'body': project['name']}, kind, key, '1', '', actor['id'])


def test_bulk_assigns_one_worker_to_two_projects_without_copying_project_context(workbench):
    client, store, runtime, actor, projects = workbench
    before = [store.project(project['id']) for project in projects]
    response = client.post('/api/assignments/bulk', json=batch(projects))
    assert response.status_code == 200, response.text
    assert response.json() == {
        'projects': 2, 'workers': 1, 'created': 2, 'updated': 0, 'unchanged': 0,
        'assignments': [{'project_id': project['id'], 'worker_id': 'DW-T01', 'status': 'created'}
                        for project in projects],
    }
    jobs = [enqueue(store, actor, project) for project in projects]
    assert [job['input']['project_repo'] for job in jobs] == ['business/web', 'business/mobile']
    assert [job['input']['body'] for job in jobs] == ['Web checkout', 'Mobile checkout']
    assert [store.project(project['id']) for project in projects] == before
    assert [next(worker for worker in store.workers(actor, project['id']) if worker['id'] == 'DW-T01')['state']
            for project in projects] == ['active', 'active']


def test_one_dw_syncs_and_executes_two_repositories_with_separate_frameworks(workbench):
    client, store, runtime, actor, projects = workbench

    class OfflineGitHub:
        def issues(self, repo):
            return [{'number': 1, 'title': 'Checkout acceptance criteria', 'body': f'AC-1: {repo} checkout succeeds',
                     'url': f'https://github.com/{repo}/issues/1', 'updated_at': '2026-11-27',
                     'labels': ['dw:t01']}]

    class RecordingRunner:
        def __init__(self):
            self.calls = []

        def run(self, worker, payload, *, framework_notes, feedback, cancel_event):
            self.calls.append((worker, payload['project_repo'], framework_notes, payload['body']))
            return {'summary': 'Draft test cases', 'markdown': 'Checkout succeeds with an accepted payment.',
                    'missing_information': [], 'evidence': [payload['url']]}

    runtime.github = OfflineGitHub()
    runtime.runner = RecordingRunner()
    client.post('/api/assignments/bulk', json=batch(projects)).raise_for_status()
    assert [runtime.sync(project['id'], actor)['created'] for project in projects] == [1, 1]
    assert [store.jobs(actor, project['id'])[0]['source_key'] for project in projects] == [
        'business/web#1', 'business/mobile#1',
    ]
    assert runtime.process_one()
    assert runtime.process_one()
    assert not runtime.process_one()
    assert runtime.runner.calls == [
        ('DW-T01', 'business/web', 'Playwright with TypeScript', 'AC-1: business/web checkout succeeds'),
        ('DW-T01', 'business/mobile', 'Appium with Python', 'AC-1: business/mobile checkout succeeds'),
    ]
    assert [store.jobs(actor, project['id'])[0]['status'] for project in projects] == [
        'awaiting_review', 'awaiting_review',
    ]
    second_workers = store.workers(actor, projects[1]['id'])
    second_jobs = store.jobs(actor, projects[1]['id'])
    second_project = store.project(projects[1]['id'])
    store.worker_state(actor, projects[0]['id'], 'DW-T01', 'paused')
    store.update_project(actor, projects[0]['id'], {**store.project(projects[0]['id']),
                         'repo': 'business/web-next', 'framework_notes': 'Cypress'})
    assert store.workers(actor, projects[1]['id']) == second_workers
    assert store.jobs(actor, projects[1]['id']) == second_jobs
    assert store.project(projects[1]['id']) == second_project


@pytest.mark.parametrize('restriction', ['actor_scope', 'actor_role', 'person_scope', 'person_role', 'missing_person'])
def test_late_scope_or_person_failure_rolls_back_all_appointments(workbench, restriction):
    client, store, runtime, actor, projects = workbench
    payload = batch(projects)
    if restriction.startswith('actor'):
        store.add_user('limited', 'Limited', ['assigner'] if restriction == 'actor_role' else ROLES,
                       [projects[0]['id']], 'limited-token')
        client.headers['authorization'] = 'Bearer limited-token'
    else:
        store.add_user('limited', 'Limited', ['owner'] if restriction == 'person_role' else ROLES,
                       [projects[0]['id']], 'limited-token')
        payload['appointment']['technical_owner'] = 'missing' if restriction == 'missing_person' else 'limited'
    before = persisted(store)
    response = client.post('/api/assignments/bulk', json=payload)
    assert response.status_code == (404 if restriction == 'missing_person' else 403), response.text
    assert persisted(store) == before


def test_identical_replay_preserves_running_job_claim_version_and_audit(workbench):
    client, store, runtime, actor, projects = workbench
    payload = batch(projects)
    client.post('/api/assignments/bulk', json=payload).raise_for_status()
    enqueue(store, actor, projects[0])
    running = store.claim()
    cancelled = threading.Event()
    runtime.current = (running, cancelled)
    before = persisted(store)
    response = client.post('/api/assignments/bulk', json=payload)
    assert response.status_code == 200, response.text
    assert {key: response.json()[key] for key in ('created', 'updated', 'unchanged')} == {
        'created': 0, 'updated': 0, 'unchanged': 2,
    }
    assert persisted(store) == before
    assert store.claim_valid(running['id'], running['claim_token'])
    assert not cancelled.is_set()


def test_unchanged_appointment_still_checks_current_person_permissions(workbench):
    client, store, runtime, actor, projects = workbench
    store.add_user('technician', 'Technician', ['technical'], ['*'], 'technician-token')
    payload = batch(projects, technical_owner='technician')
    client.post('/api/assignments/bulk', json=payload).raise_for_status()
    with store.transaction() as db:
        db.execute("UPDATE users SET projects='[]' WHERE id='technician'")
    before = persisted(store)
    assert client.post('/api/assignments/bulk', json=payload).status_code == 403
    assert persisted(store) == before


def test_changed_appointment_supersedes_only_selected_worker_and_cancels_after_commit(workbench):
    client, store, runtime, actor, projects = workbench
    client.post('/api/assignments/bulk', json=batch(projects, ('DW-T01', 'DW-T02'))).raise_for_status()
    selected = enqueue(store, actor, projects[0])
    other_worker = enqueue(store, actor, projects[0], 'DW-T02')
    other_project = enqueue(store, actor, projects[1])
    running = store.claim()
    cancelled = threading.Event()
    runtime.current = (running, cancelled)
    response = client.post('/api/assignments/bulk', json=batch(projects[:1], sla_hours=8))
    assert response.status_code == 200, response.text
    assert response.json()['updated'] == 1
    assert response.json()['created'] == response.json()['unchanged'] == 0
    assert cancelled.is_set()
    assert store.detail(actor, selected['id'])['job']['status'] == 'superseded'
    assert store.detail(actor, other_worker['id'])['job']['status'] == 'queued'
    assert store.detail(actor, other_project['id'])['job']['status'] == 'queued'
    worker = next(item for item in store.workers(actor, projects[0]['id']) if item['id'] == 'DW-T01')
    assert worker['version'] == 2
    assert worker['sla_hours'] == 8


def test_failed_batch_preserves_running_job_and_does_not_signal_runtime(workbench):
    client, store, runtime, actor, projects = workbench
    client.post('/api/assignments/bulk', json=batch(projects)).raise_for_status()
    enqueue(store, actor, projects[0])
    running = store.claim()
    cancelled = threading.Event()
    runtime.current = (running, cancelled)
    store.add_user('scoped', 'Scoped owner', ROLES, [projects[0]['id']], 'scoped-token')
    client.headers['authorization'] = 'Bearer scoped-token'
    before = persisted(store)
    response = client.post('/api/assignments/bulk', json=batch(projects, sla_hours=12))
    assert response.status_code == 403
    assert persisted(store) == before
    assert store.claim_valid(running['id'], running['claim_token'])
    assert not cancelled.is_set()


@pytest.mark.parametrize(('field', 'values'), [
    ('project_ids', []), ('worker_ids', []), ('project_ids', ['duplicate', 'duplicate']),
    ('worker_ids', ['DW-T01', 'DW-T01']), ('project_ids', [f'p{i}' for i in range(21)]),
    ('worker_ids', [f'DW-{i}' for i in range(8)]), ('worker_ids', ['DW-UNKNOWN']),
    ('project_ids', ['']), ('worker_ids', ['']),
])
def test_duplicate_empty_unknown_or_oversized_selection_has_no_side_effects(workbench, field, values):
    client, store, runtime, actor, projects = workbench
    payload = {**batch(projects), field: values}
    before = persisted(store)
    assert client.post('/api/assignments/bulk', json=payload).status_code == 422
    assert persisted(store) == before


@pytest.mark.parametrize('hours', [0, -1, 169, 'NaN', 'Infinity'])
def test_invalid_sla_has_no_side_effects(workbench, hours):
    client, store, runtime, actor, projects = workbench
    before = persisted(store)
    assert client.post('/api/assignments/bulk', json=batch(projects, sla_hours=hours)).status_code == 422
    assert persisted(store) == before


def test_missing_project_after_valid_project_rolls_back(workbench):
    client, store, runtime, actor, projects = workbench
    before = persisted(store)
    payload = batch([projects[0], {'id': 'missing'}])
    assert client.post('/api/assignments/bulk', json=payload).status_code == 404
    assert persisted(store) == before


def test_portfolio_reports_real_scoped_project_metadata_and_work_counts(workbench):
    client, store, runtime, actor, projects = workbench
    client.post('/api/assignments/bulk', json=batch(projects, ('DW-T01', 'DW-T02'))).raise_for_status()
    store.worker_state(actor, projects[0]['id'], 'DW-T02', 'paused')
    first = enqueue(store, actor, projects[0])
    enqueue(store, actor, projects[0], kind='sample', key='sample-fixture')
    enqueue(store, actor, projects[1])
    with store.transaction() as db:
        db.execute("UPDATE projects SET last_sync='2026-11-27T00:00:00+00:00',last_error='Rate limited' WHERE id=?", (projects[0]['id'],))
        db.execute("UPDATE jobs SET status='completed' WHERE id=?", (first['id'],))
    store.add_user('reader', 'Scoped reader', ['validator'], [projects[0]['id']], 'reader-token')
    client.headers['authorization'] = 'Bearer reader-token'
    response = client.get('/api/portfolio')
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result['projects']) == 1
    project = result['projects'][0]
    assert {key: project[key] for key in ('id', 'name', 'repo', 'framework_notes', 'auto_sync', 'last_sync', 'last_error')} == {
        'id': projects[0]['id'], 'name': 'Web checkout', 'repo': 'business/web',
        'framework_notes': 'Playwright with TypeScript', 'auto_sync': False,
        'last_sync': '2026-11-27T00:00:00+00:00', 'last_error': 'Rate limited',
    }
    assert project['metrics'] == {
        'appointments': 2, 'active_workers': 1, 'paused_workers': 1,
        'total_jobs': 1, 'open_jobs': 0, 'completed_jobs': 1,
        'total_cases': 1, 'open_cases': 1, 'verified_cases': 0,
    }
    assert result['totals'] == {'projects': 1, **project['metrics']}
    assert projects[1]['id'] not in response.text
    assert 'business/mobile' not in response.text


def test_portfolio_empty_scope_and_global_totals(workbench):
    client, store, runtime, actor, projects = workbench
    client.post('/api/assignments/bulk', json=batch(projects)).raise_for_status()
    for project in projects:
        enqueue(store, actor, project)
    result = client.get('/api/portfolio').json()
    assert result['totals']['projects'] == 2
    assert result['totals']['appointments'] == 2
    assert result['totals']['active_workers'] == 1
    assert result['totals']['total_jobs'] == result['totals']['open_jobs'] == 2
    assert result['totals']['total_cases'] == result['totals']['open_cases'] == 2
    store.add_user('unassigned', 'Unassigned', ['owner'], [], 'unassigned-token')
    client.headers['authorization'] = 'Bearer unassigned-token'
    result = client.get('/api/portfolio').json()
    assert result['projects'] == []
    assert set(result['totals'].values()) == {0}


def test_endpoints_require_authentication(workbench):
    client, store, runtime, actor, projects = workbench
    client.headers.pop('authorization')
    assert client.get('/api/portfolio').status_code == 401
    assert client.post('/api/assignments/bulk', json=batch(projects)).status_code == 401
