from datetime import datetime, timezone

import pytest

from app.runtime import Runtime
from app.store import Store


class GitHub:
    def __init__(self):
        self.values = []

    def issues(self, repo):
        return self.values


class Runner:
    def run(self, worker_id, payload, **kwargs):
        return {'summary': worker_id + ' done', 'markdown': '## Môi trường\nStaging\n## Bước tái hiện\nRefresh cart\n## Kỳ vọng\n90\n## Thực tế\n100', 'missing_information': [], 'evidence': [payload.get('url', 'local') or 'local']}


class Writer:
    def __init__(self):
        self.calls = []

    def publish_bug(self, **values):
        self.calls.append(values)
        return {'url': f"https://github.com/{values['repo']}/issues/{values['number']}", 'body_applied': True, 'assignee': values['target'], 'operation_id': values['operation_id']}


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path / 'auto.sqlite3')
    store.add_user('pm', 'PM', ['owner','assigner','validator','technical'], ['*'], 'token')
    actor = store.authenticate('token')
    project = store.create_project(actor, {'name':'Pilot','repo':'org/repo','github_mode':'read_write','framework_notes':'Playwright','auto_sync':True})
    appointments = {key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    for worker_id in ('DW-T02','DW-L01'):
        store.commission(actor, project['id'], worker_id, appointments)
    github = GitHub()
    writer = Writer()
    runtime = Runtime(store, runner=Runner(), github=github, writer=writer)
    return store, actor, project, github, writer, runtime, appointments


def add_bug(github):
    github.values.append({'number': 7, 'title':'Cart loses discount on refresh', 'body':'Environment: staging. Steps to reproduce: add products then refresh. Expected result: 90. Actual result: 100.', 'url':'https://github.com/org/repo/issues/7', 'updated_at':datetime.now(timezone.utc).isoformat(), 'created_at':datetime.now(timezone.utc).isoformat(), 'labels':['bug']})


def drain(runtime, times=12):
    for _ in range(times):
        runtime.tick()
        runtime.process_one()


def test_new_bug_is_normalized_and_handed_off_without_commands(setup):
    store, actor, project, github, writer, runtime, _ = setup
    runtime.tick()
    add_bug(github)
    runtime.next_sync.clear()
    drain(runtime)
    jobs = store.jobs(actor, project['id'])
    bug_job = next(job for job in jobs if job['worker_id']=='DW-T02')
    followup = next(job for job in jobs if job['source_kind']=='handoff')
    assert bug_job['status'] == 'completed'
    assert followup['worker_id'] == 'DW-L01'
    assert len(writer.calls) == 1
    assert writer.calls[0]['target'] == 'DW-L01'
    assert store.detail(actor, bug_job['id'])['artifacts'][-1]['decision'] == 'delegated'
    assert store.notifications(actor)['unread'] > 0


def test_human_target_and_repeated_ticks_are_idempotent(setup):
    store, actor, project, github, writer, runtime, _ = setup
    store.update_project(actor, project['id'], {**project,'bug_handoff_kind':'github','bug_handoff_target':'tester-login'})
    add_bug(github)
    drain(runtime)
    assert len(writer.calls) == 1
    assert writer.calls[0]['target_kind'] == 'github'
    assert writer.calls[0]['target'] == 'tester-login'
    assert not [job for job in store.jobs(actor, project['id']) if job['source_kind']=='handoff']


def test_existing_backlog_is_baselined_until_content_changes(setup):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    github.values[0]['created_at'] = github.values[0]['updated_at'] = '2020-01-01T00:00:00+00:00'
    drain(runtime)
    assert writer.calls == []
    assert not [j for j in store.jobs(actor, project['id']) if j['worker_id']=='DW-T02']
    github.values[0]['body'] += '\nNew finding: reproduces 3/3 times.'
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls) == 1


def test_paused_employee_or_disabled_project_prevents_publication(setup):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    runtime.tick()
    while runtime.process_one():
        pass
    store.worker_state(actor, project['id'], 'DW-T02', 'paused')
    runtime.tick()
    assert writer.calls == []
    store.worker_state(actor, project['id'], 'DW-T02', 'active')
    store.update_project(actor, project['id'], {**project, 'auto_sync':False})
    runtime.tick()
    assert writer.calls == []
    store.update_project(actor, project['id'], {**project, 'auto_sync':True})
    drain(runtime)
    assert len(writer.calls) == 1


def test_daily_report_and_weekly_strategy_are_deduplicated(setup):
    store, actor, project, github, _, runtime, appointments = setup
    store.commission(actor, project['id'], 'DW-M01', appointments)
    drain(runtime, 4)
    scheduled = [job for job in store.jobs(actor, project['id']) if job['source_kind']=='schedule']
    assert len([j for j in scheduled if j['worker_id']=='DW-L01']) == 1
    assert len([j for j in scheduled if j['worker_id']=='DW-M01']) == 1


def test_approved_test_design_hands_off_to_automation(setup):
    store, actor, project, _, _, runtime, appointments = setup
    for worker_id in ('DW-T01','DW-A01'):
        store.commission(actor, project['id'], worker_id, appointments)
    job = store.enqueue(project['id'], 'DW-T01', 'Login cases', {'body':'AC: login works'}, 'manual', 'story1', '1', '', 'pm')
    runtime.process_one()
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve', '', 1)
    runtime.tick()
    automated = next(job for job in store.jobs(actor, project['id']) if job['worker_id']=='DW-A01')
    assert automated['input']['approved_testcase'] is True
    assert automated['source_kind'] == 'handoff'


def test_failed_initial_sync_does_not_turn_old_backlog_into_new_work(setup):
    store, actor, project, github, writer, runtime, _ = setup
    def unavailable(repo):
        raise RuntimeError('Temporary network outage')
    original = github.issues
    github.issues = unavailable
    runtime.tick()
    github.issues = original
    add_bug(github)
    github.values[0]['created_at'] = github.values[0]['updated_at'] = '2020-01-01T00:00:00+00:00'
    runtime.next_sync.clear()
    drain(runtime)
    assert writer.calls == []


def test_rebind_takes_new_baseline_and_never_reuses_old_test_approval(setup):
    store, actor, project, github, writer, runtime, appointments = setup
    for worker_id in ('DW-T01','DW-A01'):
        store.commission(actor, project['id'], worker_id, appointments)
    job = store.enqueue(project['id'], 'DW-T01', 'Old repo TC', {'body':'AC: old repo requirement'}, 'manual', 'old', '1', '', 'pm')
    runtime.process_one()
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve', '', 1)
    store.complete(actor, job['id'], 'Done in original repo', 1)
    runtime.tick()
    store.update_project(actor, project['id'], {**project,'repo':'org/new-repo'})
    add_bug(github)
    github.values[0]['created_at'] = github.values[0]['updated_at'] = '2020-01-01T00:00:00+00:00'
    runtime.next_sync.clear()
    drain(runtime)
    assert writer.calls == []
    assert not [j for j in store.jobs(actor, project['id']) if j['worker_id']=='DW-A01' and j['status'] not in ('superseded','completed')]


def test_configuration_changes_do_not_republish_delivered_business_input(setup):
    store, actor, project, github, writer, runtime, appointments = setup
    add_bug(github)
    drain(runtime)
    assert len(writer.calls) == 1
    store.update_project(actor, project['id'], {**project, 'framework_notes':'Cypress','bug_handoff_target':'DW-M01'})
    store.commission(actor, project['id'], 'DW-M01', appointments)
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls) == 1


def test_publication_conflict_is_held_for_same_business_input(setup):
    from app.github_write import SourceChanged
    store, actor, project, github, writer, runtime, _ = setup
    def conflict(**values):
        writer.calls.append(values)
        raise SourceChanged('The owned report was edited by a person.')
    writer.publish_bug = conflict
    add_bug(github)
    drain(runtime)
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls) == 1
    conflicted = next(job for job in store.jobs(actor,project['id']) if job['worker_id']=='DW-T02')
    from app.store import DomainError
    with pytest.raises(DomainError):
        store.retry(actor,conflicted['id'],'')
    github.values[0]['body'] += '\nNew input from author.'
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls) == 2


def test_confirmed_delivery_finalization_has_bounded_retries(setup, monkeypatch):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    original_finish = runtime.autonomy._finish
    def fail_finish(*args):
        raise RuntimeError('Local handoff unavailable')
    monkeypatch.setattr(runtime.autonomy, '_finish', fail_finish)
    drain(runtime)
    for _ in range(3):
        with store.transaction() as db:
            db.execute("UPDATE deliveries SET next_attempt_at='2000-01-01'")
        runtime.tick()
    with store.transaction() as db:
        delivery = dict(db.execute('SELECT * FROM deliveries').fetchone())
    assert delivery['state'] == 'requires_attention'
    assert delivery['result']
    assert len(writer.calls) == 1
    monkeypatch.setattr(runtime.autonomy,'_finish',original_finish)
    assert runtime.autonomy.resume_confirmed(actor,delivery['job_id'],'Local handoff service has recovered.') is True
    runtime.tick()
    assert store.detail(actor,delivery['job_id'])['job']['status']=='completed'
    assert len(writer.calls)==1


@pytest.mark.parametrize('metadata', [{'labels':[],'issue_type':'Bug'}, {'labels':[],'title':'Bug: cart loses discount'}])
def test_bug_discovery_does_not_require_manual_worker_labels(setup, metadata):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    github.values[0].update(metadata)
    drain(runtime)
    assert len(writer.calls) == 1


@pytest.mark.parametrize('sent_state', ['applying','confirmed'])
def test_restart_with_changed_binding_preserves_reconciliation_alert(setup, sent_state):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    runtime.tick()
    while runtime.process_one():
        pass
    with store.transaction() as db:
        db.execute('UPDATE deliveries SET state=?,attempts=1', (sent_state,))
    store.update_project(actor, project['id'], {**project,'repo':'org/new'})
    runtime.tick()
    with store.transaction() as db:
        assert db.execute('SELECT state FROM deliveries').fetchone()['state']=='requires_attention'
    assert writer.calls == []
    assert any(item['title']=='Nguồn công việc đã thay đổi' for item in store.notifications(actor)['items'])


def test_source_reversion_republishes_current_input_after_different_report(setup):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    first_body = github.values[0]['body']
    drain(runtime)
    github.values[0]['body'] += '\nNew B evidence.'
    runtime.next_sync.clear()
    drain(runtime)
    github.values[0]['body'] = first_body
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls) == 3


def test_return_to_already_published_input_revokes_unsent_different_work(setup):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    first_body = github.values[0]['body']
    drain(runtime)
    github.values[0]['body'] += '\nDifferent B evidence.'
    runtime.next_sync.clear()
    runtime.tick()
    pending = next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02' and j['status']=='queued')
    github.values[0]['body'] = first_body
    runtime.next_sync.clear()
    drain(runtime)
    assert store.detail(actor,pending['id'])['job']['status']=='superseded'
    assert len(writer.calls)==1


@pytest.mark.parametrize('sent_state', ['applying','confirmed'])
def test_restart_policy_change_does_not_queue_replacement_before_reconciliation(setup,sent_state):
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    runtime.tick()
    while runtime.process_one():
        pass
    with store.transaction() as db:
        db.execute('UPDATE deliveries SET state=?,attempts=1', (sent_state,))
    store.update_project(actor,project['id'],{**project,'framework_notes':'Cypress'})
    runtime.next_sync.clear()
    drain(runtime)
    assert writer.calls==[]
    assert len([j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02'])==1


def test_published_owned_block_does_not_trigger_another_bug_job(setup):
    from app.github_write import GitHubWriter
    store, actor, project, github, writer, runtime, _ = setup
    add_bug(github)
    original = writer.publish_bug
    def publish(**values):
        result = original(**values)
        github.values[0]['body'] += GitHubWriter._report_block(values['report'],values['target_kind'],values['target'],values['operation_id'])
        github.values[0]['updated_at'] = datetime.now(timezone.utc).isoformat()
        return result
    writer.publish_bug = publish
    drain(runtime)
    runtime.next_sync.clear()
    drain(runtime)
    assert len(writer.calls)==1
    assert len([j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02'])==1
