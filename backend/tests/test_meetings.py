"""Meeting discussion must remain isolated from delegated business execution."""

import pytest
from fastapi.testclient import TestClient

from app.assignments import portfolio
from app.dashboard import snapshot
from app.runtime import Runtime
from app.store import DomainError, Store


class OpinionRunner:
    def __init__(self, callback=None):
        self.turns = []
        self.callback = callback

    def run(self, worker_id, payload, **kwargs):
        assert kwargs.pop('meeting') is True
        self.turns.append((worker_id, payload))
        if self.callback:
            self.callback()
        return {'summary': 'Đề xuất theo vai trò', 'markdown': 'Cần xác minh phạm vi trước khi triển khai.',
                'missing_information': [], 'evidence': [],
                'team_decision': {'outcome': 'approve', 'reason': 'This must never approve a business case.'}}


@pytest.fixture
def office(tmp_path):
    store = Store(tmp_path / 'meetings.sqlite3')
    store.add_user('host', 'Host', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'host-token')
    host = store.authenticate('host-token')
    project = store.create_project(host, {'name': 'Meeting project', 'repo': 'org/repo', 'framework_notes': '', 'auto_sync': False})
    appointment = {key: 'host' for key in ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')}
    for worker in ('DW-A01', 'DW-T01'):
        store.commission(host, project['id'], worker, appointment)
    store.add_user('reader', 'Reader', ['technical'], [project['id']], 'reader-token')
    store.add_user('outside', 'Outside', ['owner'], [], 'outside-token')
    runner = OpinionRunner()
    runtime = Runtime(store, runner=runner, github=object())
    return store, host, project, appointment, runtime, runner


def create(office, participants=None):
    _, host, project, _, runtime, _ = office
    return runtime.meetings.create(host, project['id'], {'title': 'Release scope', 'agenda': 'Discuss missing acceptance criteria',
        'participant_ids': participants or ['DW-A01', 'DW-T01']})


def test_round_is_serial_real_runner_discussion_without_business_approval(office):
    store, host, project, _, runtime, runner = office
    room = create(office)
    identifier = room['meeting']['id']
    runtime.meetings.message(host, identifier, 'Please assess the available facts.')
    runtime.meetings.start_round(host, identifier)
    assert len(store.jobs(host, project['id'])) == 1
    assert runtime.process_one()
    midway = runtime.meetings.detail(host, identifier)
    assert [m['worker_id'] for m in midway['messages'] if m['kind'] == 'dw'] == ['DW-A01']
    assert [j['status'] for j in reversed(store.jobs(host, project['id']))] == ['completed', 'queued']
    assert runtime.process_one()
    room = runtime.meetings.detail(host, identifier)
    assert room['meeting']['status'] == 'awaiting_host'
    assert [m['worker_id'] for m in room['messages'] if m['kind'] == 'dw'] == ['DW-A01', 'DW-T01']
    assert runner.turns[1][1]['meeting']['transcript'][-1]['worker_id'] == 'DW-A01'
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM deliveries').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM work_cases').fetchone()[0] == 0
    assert portfolio(store, host)['totals']['total_jobs'] == 0
    dashboard = snapshot(runtime, host)
    assert all(item['metrics']['open'] == 0 for item in dashboard['employees'])


def test_project_access_and_management_are_checked_for_each_mutation(office):
    store, host, project, _, runtime, _ = office
    room = create(office)
    identifier = room['meeting']['id']
    reader = store.authenticate('reader-token')
    outside = store.authenticate('outside-token')
    assert runtime.meetings.list(outside)['items'] == []
    for action in (lambda: runtime.meetings.detail(outside, identifier),
                   lambda: runtime.meetings.message(outside, identifier, 'Hidden'),
                   lambda: runtime.meetings.start_round(reader, identifier),
                   lambda: runtime.meetings.create(reader, project['id'], {'title': 'No', 'agenda': 'No', 'participant_ids': ['DW-A01']})):
        with pytest.raises(DomainError) as error:
            action()
        assert error.value.status == 403
    assert runtime.meetings.message(reader, identifier, 'Project member question')['messages'][-1]['author_name'] == 'Reader'


def test_inactive_or_cross_project_participants_are_rejected(office):
    store, host, project, _, runtime, _ = office
    for participants in (['DW-M01'], ['DW-T01', 'DW-T01'], ['unknown']):
        with pytest.raises(DomainError):
            create(office, participants)
    room = create(office)
    store.worker_state(host, project['id'], 'DW-A01', 'paused')
    with pytest.raises(DomainError):
        runtime.meetings.start_round(host, room['meeting']['id'])
    assert store.jobs(host, project['id']) == []


@pytest.mark.parametrize('change', ['appointment', 'project', 'pause', 'conclude'])
def test_changed_authority_discards_in_flight_opinion_and_never_schedules_stale_turn(office, change):
    store, host, project, appointment, runtime, runner = office
    room = create(office)
    identifier = room['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    def mutate():
        if change == 'appointment':
            store.commission(host, project['id'], 'DW-A01', appointment)
        elif change == 'project':
            store.update_project(host, project['id'], {'name': 'Changed', 'repo': 'org/new', 'framework_notes': '', 'auto_sync': False})
        elif change == 'pause':
            store.worker_state(host, project['id'], 'DW-A01', 'paused')
        else:
            runtime.meetings.conclude(host, identifier, {'minutes': 'Host closed discussion.', 'decisions': [], 'actions': []})
    runner.callback = mutate
    assert runtime.process_one()
    result = runtime.meetings.detail(host, identifier)
    assert not [m for m in result['messages'] if m['kind'] == 'dw']
    assert result['participants'][0]['state'] == 'cancelled'
    if change in ('project', 'conclude'):
        assert not any(j['status'] in ('queued', 'running') for j in store.jobs(host, project['id']))


def test_completion_and_restart_are_idempotent_and_only_host_starts_next_round(office):
    store, host, project, _, runtime, _ = office
    identifier = create(office)['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    with pytest.raises(DomainError):
        runtime.meetings.start_round(host, identifier)
    job = store.claim()
    store.recover_interrupted()
    runtime.meetings.reconcile()
    assert len(store.jobs(host, project['id'])) == 1
    assert runtime.process_one()
    runtime.meetings.reconcile()
    runtime.meetings.reconcile()
    assert len(store.jobs(host, project['id'])) == 2
    assert runtime.process_one()
    assert not runtime.process_one()
    for _ in range(2):
        runtime.meetings.start_round(host, identifier)
        assert runtime.process_one()
        assert runtime.process_one()
    with pytest.raises(DomainError) as error:
        runtime.meetings.start_round(host, identifier)
    assert error.value.status == 409
    assert len([m for m in runtime.meetings.detail(host, identifier)['messages'] if m['kind'] == 'dw']) == 6


def test_failed_turn_is_persisted_and_next_dw_can_contribute(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office)['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    runner.callback = lambda: (_ for _ in ()).throw(RuntimeError('Codex unavailable'))
    assert runtime.process_one()
    runner.callback = None
    assert runtime.process_one()
    room = runtime.meetings.detail(host, identifier)
    assert [p['state'] for p in room['participants']] == ['failed', 'contributed']
    assert room['meeting']['status'] == 'awaiting_host'
    assert len([m for m in room['messages'] if m['kind'] == 'dw']) == 1


def test_confirmed_actions_have_provenance_and_normal_approval_guards(office):
    store, host, project, _, runtime, _ = office
    identifier = create(office)['meeting']['id']
    values = {'minutes': 'Agreed follow-up.', 'decisions': ['Clarify criteria first'], 'actions': [
        {'title': 'Clarify scope', 'body': 'Ask product owner', 'assignee_kind': 'human', 'assignee_id': 'reader', 'deadline': '2026-12-01'},
        {'title': 'Prepare automation', 'body': 'Implementation still needs test approval', 'assignee_kind': 'dw', 'assignee_id': 'DW-A01', 'deadline': '2026-12-02'}]}
    room = runtime.meetings.conclude(host, identifier, values)
    assert len(room['actions']) == 2
    assert room['actions'][0]['assignee_name'] == 'Reader'
    assert room['actions'][0]['deadline'] == '2026-12-01'
    assert room['actions'][1]['job_id']
    assert runtime.meetings.conclude(host, identifier, values)['actions'] == room['actions']
    assert len(store.jobs(host, project['id'])) == 1
    job = store.jobs(host, project['id'])[0]
    assert job['source_kind'] == 'manual'
    assert job['input']['meeting_provenance']['meeting_id'] == identifier
    assert not job['input'].get('approved_testcase')
    assert runtime.process_one()
    assert store.detail(host, job['id'])['job']['status'] == 'needs_input'
    assert len(portfolio(store, host)['projects']) == 1
    with pytest.raises(DomainError):
        runtime.meetings.message(host, identifier, 'Too late')


def test_input_flag_cannot_bypass_manual_a01_approval(office):
    store, host, project, _, runtime, runner = office
    job = store.enqueue(project['id'], 'DW-A01', 'Spoof', {'task_kind': 'meeting_turn', 'meeting': {'id': 'fake'}},
                        'manual', 'manual-spoof', 'v1', '', host['id'])
    assert runtime.process_one()
    assert runner.turns == []
    assert store.detail(host, job['id'])['job']['status'] == 'needs_input'


def test_unassociated_meeting_source_job_is_rejected_without_running(office):
    store, host, project, _, runtime, runner = office
    job = store.enqueue(project['id'], 'DW-A01', 'Spoof', {'task_kind': 'meeting_turn'},
                        'meeting_turn', 'fake', 'v1', '', host['id'])
    assert runtime.process_one()
    assert runner.turns == []
    assert store.detail(host, job['id'])['job']['status'] in ('cancelled', 'exception')


def test_minutes_and_transcript_redact_credentials(office):
    _, host, _, _, runtime, _ = office
    identifier = create(office)['meeting']['id']
    room = runtime.meetings.message(host, identifier, 'token=ghp_abcdefghijklmnopqrstuvwxyz1234567890')
    assert 'ghp_' not in room['messages'][-1]['text']
    room = runtime.meetings.save_minutes(host, identifier, {'minutes': 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz', 'decisions': []})
    assert 'abcdefghijklmnopqrstuvwxyz' not in room['meeting']['minutes']


@pytest.mark.parametrize('projection', ['employee', 'plan', 'metrics'])
def test_discussion_does_not_enter_employee_business_metrics_or_plan(office, projection):
    store, host, project, _, runtime, runner = office
    identifier = create(office, ['DW-A01'])['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    if projection == 'employee':
        assert runtime.office.detail(host, 'DW-A01')['metrics']['open'] == 0
    elif projection == 'plan':
        assert runtime.office.plan(host, 'DW-A01')['commitments'] == []
    else:
        assert store.metrics(host, project['id'])['total'] == 0


def test_failed_discussion_creates_no_business_email_intent(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office, ['DW-A01'])['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    runner.callback = lambda: (_ for _ in ()).throw(RuntimeError('Codex unavailable'))
    runtime.process_one()
    runtime.notifications.collect()
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM email_outbox').fetchone()[0] == 0


def test_failed_discussion_cannot_be_retried_through_business_route(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office, ['DW-A01'])['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    runner.callback = lambda: (_ for _ in ()).throw(RuntimeError('Codex unavailable'))
    runtime.process_one()
    job = store.jobs(host, project['id'])[0]
    with pytest.raises(DomainError) as error:
        store.retry(host, job['id'], 'retry through business route', True)
    assert error.value.status == 409


def test_complete_callback_cannot_duplicate_message_or_next_job(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office)['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    job = store.claim()
    result = runner.run(job['worker_id'], runtime.meetings.payload(job), meeting=True)
    assert runtime.meetings.complete(job, result)
    assert not runtime.meetings.complete(job, result)
    assert len(store.jobs(host, project['id'])) == 2
    assert len(runtime.meetings.detail(host, identifier)['messages']) == 1


def test_meeting_routes_require_session_recheck_scope_and_reject_authority_flags(tmp_path):
    from app.main import create_app

    app = create_app(tmp_path, background=False, runner=OpinionRunner(), github=object(), ui_demo=True)
    store = app.state.store
    store.add_user('host', 'Host', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'host-token')
    host = store.authenticate('host-token')
    project = store.create_project(host, {'name': 'Scoped', 'repo': '', 'framework_notes': '', 'auto_sync': False})
    appointment = {key: 'host' for key in ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')}
    store.commission(host, project['id'], 'DW-A01', appointment)
    store.add_user('reader', 'Reader', ['technical'], [project['id']], 'reader-token')
    session = store.create_session(store.authenticate('reader-token'))
    values = {'title': 'API meeting', 'agenda': 'Review facts', 'participant_ids': ['DW-A01']}
    with TestClient(app) as client:
        assert client.get('/api/meetings').status_code == 401
        client.headers['authorization'] = 'Bearer host-token'
        assert client.post('/api/projects/' + project['id'] + '/meetings', json={**values, 'approved_testcase': True}).status_code == 422
        response = client.post('/api/projects/' + project['id'] + '/meetings', json=values)
        assert response.status_code == 200
        identifier = response.json()['meeting']['id']
        assert client.post('/api/meetings/' + identifier + '/messages', json={'text': 'Question', 'task_kind': 'meeting_turn'}).status_code == 422
        assert client.post('/api/meetings/' + identifier + '/conclude', json={'minutes': 'Minutes', 'decisions': [], 'actions': [
            {'title': 'Unknown action', 'assignee_kind': 'human', 'assignee_id': 'reader', 'deadline': 'tomorrow'}]}).status_code == 422
        assert client.post('/api/meetings/' + identifier + '/conclude', json={'minutes': 'Minutes', 'decisions': [], 'actions': [
            {'title': 'No authority', 'assignee_kind': 'dw', 'assignee_id': 'DW-A01', 'deadline': '2026-12-01', 'approved_testcase': True}]}).status_code == 422
        client.headers.pop('authorization')
        client.cookies.set('dw_session', session)
        assert client.get('/api/meetings/' + identifier).status_code == 200
        assert client.post('/api/meetings/' + identifier + '/rounds', json={}).status_code == 403
        assert client.put('/api/meetings/' + identifier + '/minutes', json={'minutes': 'No', 'decisions': []}).status_code == 403
        with store.transaction() as db:
            db.execute("UPDATE users SET projects='[]' WHERE id='reader'")
        assert client.get('/api/meetings/' + identifier).status_code == 403
        assert client.post('/api/meetings/' + identifier + '/messages', json={'text': 'No'}).status_code == 403


def test_revoked_host_project_scope_stops_already_queued_round(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office)['meeting']['id']
    runtime.meetings.start_round(host, identifier)
    with store.transaction() as db:
        db.execute("UPDATE users SET projects='[]' WHERE id='host'")
    assert not runtime.process_one()
    assert runner.turns == []
    assert all(job['status'] == 'cancelled' for job in store.jobs(host, project['id']))


def test_host_identity_does_not_replace_normal_dw_business_assignment_role(office):
    store, host, project, _, runtime, _ = office
    identifier = create(office)['meeting']['id']
    with store.transaction() as db:
        db.execute("UPDATE users SET roles='[\"technical\"]' WHERE id='host'")
    demoted = store.authenticate('host-token')
    assert runtime.meetings.save_minutes(demoted, identifier, {'minutes': 'Host notes', 'decisions': []})['can_manage']
    with pytest.raises(DomainError) as error:
        runtime.meetings.conclude(demoted, identifier, {'minutes': 'Host notes', 'decisions': [], 'actions': [
            {'title': 'Implement', 'assignee_kind': 'dw', 'assignee_id': 'DW-A01', 'deadline': '2026-12-01'}]})
    assert error.value.status == 403
    assert store.jobs(host, project['id']) == []


def test_another_scoped_owner_can_start_round_after_original_host_loses_scope(office):
    store, host, project, _, runtime, runner = office
    identifier = create(office)['meeting']['id']
    store.add_user('new-owner', 'New owner', ['owner'], [project['id']], 'new-owner-token')
    owner = store.authenticate('new-owner-token')
    with store.transaction() as db:
        db.execute("UPDATE users SET projects='[]' WHERE id='host'")
    room = runtime.meetings.start_round(owner, identifier)
    assert room['meeting']['status'] == 'round_running'
    assert runtime.process_one()
    assert runtime.process_one()
    assert [m['worker_id'] for m in runtime.meetings.detail(owner, identifier)['messages']] == ['DW-A01', 'DW-T01']


@pytest.mark.parametrize('in_flight', [False, True])
def test_revoked_non_host_management_role_stops_its_round_grant(office, in_flight):
    store, host, project, _, runtime, runner = office
    identifier = create(office)['meeting']['id']
    store.add_user('new-owner', 'New owner', ['owner'], [project['id']], 'new-owner-token')
    owner = store.authenticate('new-owner-token')
    runtime.meetings.start_round(owner, identifier)
    def demote():
        with store.transaction() as db:
            db.execute("UPDATE users SET roles='[\"technical\"]' WHERE id='new-owner'")
    if in_flight:
        runner.callback = demote
        assert runtime.process_one()
    else:
        demote()
        assert not runtime.process_one()
    assert runtime.meetings.detail(host, identifier)['messages'] == []
    assert not any(job['status'] in ('queued', 'running') for job in store.jobs(host, project['id']))
