"""Read-only GitHub keeps real local Testing work and internal handoffs active."""

import json
from pathlib import Path

import pytest

from app.automation import ExecutionRevoked
from app.runtime import Runtime
from app.store import DomainError
from test_automation_execution import execution, git
from test_teamwork import team, issue, run, GitHub, Runner, Writer
from test_pr_review_followup import followup
from test_ci_monitor import setup as ci_setup


def poison(*args, **kwargs):
    raise AssertionError('Read-only workflow attempted a GitHub mutation')


def readonly(store, project):
    # Mode changes need no remote access; preserve the fixture's source/version binding.
    with store.transaction() as db:
        columns = {row['name'] for row in db.execute('PRAGMA table_info(projects)')}
        if 'github_mode' in columns:
            db.execute("UPDATE projects SET github_mode='read_only' WHERE id=?", (project['id'],))
    return {**store.project(project['id']), 'github_mode':'read_only'}


@pytest.mark.parametrize('repair,status', [(True,'passed'), (False,'failed')])
def test_read_only_a01_edits_tests_and_commits_locally_without_publication(execution, monkeypatch, repair, status):
    store, actor, project, job, repository, coder, executor = execution
    project = readonly(store, project)
    coder.repair = repair
    for name in ('push','publish_pr','revise_pr'):
        monkeypatch.setattr(repository, name, poison)
    result = executor.execute(job, job['input'], project)
    execution_state = result['execution']
    assert execution_state['phase'] == 'local_completed'
    assert execution_state['publication'] == 'local'
    assert execution_state['test_status'] == status
    assert execution_state['pr_url'] == ''
    assert execution_state['pr_number'] is None
    assert execution_state['commit_sha'] == git(Path(execution_state['workspace']), 'rev-parse', 'HEAD')
    assert execution_state['checks'][-1]['exit_code'] == (0 if repair else 1)
    assert 'test_generated.py' in execution_state['patch']
    assert executor._load(job['id'])['remote_effect'] == 0
    assert git(repository.source, 'status', '--porcelain') == ''
    count = len(coder.calls)
    assert executor.execute(job, job['input'], project) == result
    assert len(coder.calls) == count


def test_read_only_team_still_designs_reviews_and_hands_off_locally(team, monkeypatch):
    store, actor, project, _, github, writer, runtime = team
    project = readonly(store, project)
    monkeypatch.setattr(writer, 'publish_bug', poison)
    monkeypatch.setattr(writer, 'publish_work', poison)
    issue(github, 1, 'Apply discount', ['feature'])
    run(runtime)
    jobs = [job for job in store.jobs(actor, project['id']) if job['source_url'].endswith('/1')]
    assert {job['worker_id'] for job in jobs} == {'DW-T01','DW-L01','DW-A01'}
    assert all(job['status'] == 'completed' for job in jobs)
    automation = next(job for job in jobs if job['worker_id'] == 'DW-A01')
    assert automation['input']['testcase_approval']['kind'] == 'peer_review'
    receipts = runtime.autonomy.team.receipts(actor)['items']
    assert any(receipt['from_job_id'] == automation['id'] and receipt['target_kind'] == 'person' for receipt in receipts)
    with store.transaction() as db:
        delivered = list(db.execute('SELECT * FROM deliveries WHERE issue_number=1'))
    assert delivered and all(row['effect_kind'] == 'local' for row in delivered)
    assert all(json.loads(row['result'])['publication'] == 'local' for row in delivered)
    assert all(json.loads(row['result'])['body_applied'] is False for row in delivered)


def test_read_only_github_assignee_route_becomes_internal_review(team, monkeypatch):
    store, actor, project, _, github, writer, runtime = team
    project = readonly(store, project)
    with store.transaction() as db:
        db.execute("UPDATE projects SET bug_handoff_kind='github',bug_handoff_target='external-login' WHERE id=?", (project['id'],))
    monkeypatch.setattr(writer, 'publish_bug', poison)
    issue(github, 2, 'Cart defect', ['bug'])
    run(runtime)
    bug = next(job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-T02')
    receipt = next(receipt for receipt in runtime.autonomy.team.receipts(actor)['items'] if receipt['from_job_id'] == bug['id'])
    assert bug['status'] == 'completed'
    assert receipt['target_kind'] == 'person' and receipt['target'] == 'pm'
    assert 'GitHub' in receipt['reason']


@pytest.mark.parametrize('state,attempts,result', [('queued',0,None), ('applying',1,None), ('confirmed',1,{'url':'https://github.com/org/repo/issues/2','body_applied':True})])
def test_read_only_never_replays_pending_remote_deliveries(team, monkeypatch, state, attempts, result):
    store, actor, project, _, github, writer, runtime = team
    issue(github, 2, 'Cart defect', ['bug'])
    runtime.next_sync.clear()
    runtime.sync(project['id'], actor)
    while runtime.process_one():
        pass
    with store.transaction() as db:
        delivery = db.execute("SELECT * FROM deliveries WHERE effect_kind='bug'").fetchone()
        assert delivery
        db.execute('UPDATE deliveries SET state=?,attempts=?,result=? WHERE id=?',
                   (state, attempts, json.dumps(result) if result else None, delivery['id']))
    readonly(store, project)
    monkeypatch.setattr(writer, 'publish_bug', poison)
    runtime.autonomy.deliver()
    with store.transaction() as db:
        final = db.execute('SELECT * FROM deliveries WHERE id=?', (delivery['id'],)).fetchone()
    assert final['state'] == ('completed' if attempts == 0 else 'requires_attention')
    if attempts:
        assert final['effect_kind'] == 'bug'
        assert final['attempts'] == attempts
        assert final['result'] == (json.dumps(result) if result else None)
    else:
        assert final['effect_kind'] == 'local'
        assert json.loads(final['result'])['publication'] == 'local'


@pytest.mark.parametrize('remote_effect', [False, True])
def test_read_only_holds_a01_remote_intent_and_rejects_publication_retry(execution, monkeypatch, remote_effect):
    store, actor, project, job, repository, _, executor = execution
    project = readonly(store, project)
    executor._ensure(job, project)
    executor._save(job['id'], phase='pushing', remote_effect=remote_effect, publication_attempts={'push':1,'pr':0})
    monkeypatch.setattr(repository, 'push', poison)
    with pytest.raises(ExecutionRevoked, match='GitHub'):
        executor.execute(job, job['input'], project)
    assert executor._load(job['id'])['phase'] == 'requires_attention'
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='exception' WHERE id=?", (job['id'],))
    with pytest.raises(DomainError) as error:
        executor.prepare_retry(actor, job['id'], 'Reconcile existing operation')
    assert error.value.status == 409
    assert executor._load(job['id'])['publication_attempts']['push'] == 1


def test_read_only_initial_existing_unlabeled_backlog_is_taken_locally(team, monkeypatch):
    store, actor, project, _, github, writer, runtime = team
    readonly(store, project)
    with store.transaction() as db:
        db.execute("UPDATE projects SET baseline_repo='' WHERE id=?", (project['id'],))
    monkeypatch.setattr(writer, 'publish_work', poison)
    issue(github, 10, 'Apply discount', [])
    github.values[0]['created_at'] = github.values[0]['updated_at'] = '2020-01-01T00:00:00Z'
    run(runtime)
    jobs = [job for job in store.jobs(actor, project['id']) if job['source_url'].endswith('/10')]
    assert {job['worker_id'] for job in jobs} == {'DW-T01','DW-L01','DW-A01'}
    assert all(job['status'] == 'completed' for job in jobs)
    count = len(jobs)
    run(runtime)
    assert len([job for job in store.jobs(actor, project['id']) if job['source_url'].endswith('/10')]) == count


def test_read_only_story_review_runs_actual_local_a01_tests(execution, monkeypatch):
    store, actor, project, original, repository, coder, executor = execution
    project = readonly(store, project)
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='cancelled',claim_token=NULL WHERE id=?", (original['id'],))
    appointments = {key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    for worker in ('DW-T01','DW-L01'):
        store.commission(actor, project['id'], worker, appointments)
    writer, github = Writer(), GitHub()
    for name in ('push','publish_pr','revise_pr'):
        monkeypatch.setattr(repository, name, poison)
    monkeypatch.setattr(writer, 'publish_work', poison)
    runtime = Runtime(store, runner=Runner(), github=github, writer=writer, automation=executor)
    issue(github, 1, 'Apply discount', ['feature'])
    run(runtime, 14)
    jobs = [job for job in store.jobs(actor, project['id']) if job['source_url'].endswith('/1')]
    assert {job['worker_id'] for job in jobs} == {'DW-T01','DW-L01','DW-A01'}
    assert all(job['status'] == 'completed' for job in jobs)
    a01 = next(job for job in jobs if job['worker_id'] == 'DW-A01')
    assert a01['input']['testcase_approval']['kind'] == 'peer_review'
    evidence = store.detail(actor, a01['id'])['artifacts'][-1]['result']['execution']
    assert evidence['phase'] == 'local_completed' and evidence['publication'] == 'local'
    assert evidence['test_status'] == 'passed' and evidence['checks'][-1]['exit_code'] == 0
    assert 'assert 90 == 90' in (Path(evidence['workspace'])/'tests/test_generated.py').read_text()
    assert len(coder.calls) == 2


@pytest.mark.parametrize('tamper', [False, True])
def test_read_only_failed_a01_accepts_bounded_a02_feedback_on_exact_local_commit(execution, monkeypatch, tamper):
    store, actor, project, job, repository, coder, executor = execution
    project = readonly(store, project)
    coder.repair = False
    store.commission(actor, project['id'], 'DW-A02', {key:'pm' for key in
                     ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    with store.transaction() as db:
        payload = {**job['input'], 'autonomy':{'team_workflow':True,'background_only':True,'project_version':project['version']}}
        db.execute('UPDATE jobs SET input=? WHERE id=?', (json.dumps(payload), job['id']))
    store.release(job['id'], job['claim_token'])
    for name in ('push','publish_pr','revise_pr'):
        monkeypatch.setattr(repository, name, poison)
    runner = Runner()
    runner.failure = 'automation_issue'
    runtime = Runtime(store, runner=runner, github=GitHub(), automation=executor)
    runtime.autonomy.writer.publish_work = poison
    assert runtime.process_one()
    runtime.autonomy.deliver()
    failed = executor._load(job['id'])
    assert failed['phase'] == 'local_completed' and failed['test_status'] == 'failed'
    analysis = next(item for item in store.jobs(actor, project['id']) if item['worker_id'] == 'DW-A02')
    assert analysis['input']['automation_execution']['checks'][-1]['exit_code'] == 1
    if tamper:
        payload = analysis['input']
        payload['automation_execution']['commit_sha'] = 'f'*40
        with store.transaction() as db:
            db.execute('UPDATE jobs SET input=? WHERE id=?', (json.dumps(payload), analysis['id']))
    coder.repair = True
    assert runtime.process_one()
    runtime.autonomy.deliver()
    if tamper:
        assert store.detail(actor, job['id'])['job']['status'] == 'completed'
        assert executor._load(job['id'])['commit_sha'] == failed['commit_sha']
        assert not store.detail(actor, job['id'])['artifacts'][-1]['result']['execution']['pr_url']
        with store.transaction() as db:
            assert db.execute('SELECT COUNT(*) FROM automation_feedback').fetchone()[0] == 0
        return
    assert store.detail(actor, job['id'])['job']['status'] == 'queued'
    assert runtime.process_one()
    runtime.autonomy.deliver()
    final = executor._load(job['id'])
    assert final['phase'] == 'local_completed' and final['test_status'] == 'passed'
    assert final['revision_round'] == 1 and final['commit_sha'] != failed['commit_sha']
    assert final['remote_effect'] == 0 and not final['pr_url']
    assert len(store.detail(actor, job['id'])['artifacts']) == 2
    assert len([item for item in store.jobs(actor, project['id']) if item['worker_id'] == 'DW-A01']) == 1


def test_a01_observes_current_mode_after_commit_before_publication(execution, monkeypatch):
    store, actor, project, job, repository, _, executor = execution
    commit = repository.commit
    def local_commit(*args, **kwargs):
        value = commit(*args, **kwargs)
        readonly(store, project)
        return value
    monkeypatch.setattr(repository, 'commit', local_commit)
    monkeypatch.setattr(repository, 'push', poison)
    result = executor.execute(job, job['input'], project)
    assert result['execution']['phase'] == 'local_completed'
    assert executor._load(job['id'])['remote_effect'] == 0


def test_read_only_review_monitor_does_not_requeue_old_pr_publication(followup, monkeypatch):
    store, actor, project, job, repository, coder, executor, reviews, runtime = followup
    readonly(store, project)
    for name in ('push','publish_pr','revise_pr'):
        monkeypatch.setattr(repository, name, poison)
    reviews.change(1)
    runtime.pr_reviews.poll_project(project)  # Deliberately use a stale writable snapshot.
    assert store.detail(actor, job['id'])['job']['status'] == 'completed'
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM pr_review_batches').fetchone()[0] == 0
    assert executor._load(job['id'])['remote_effect'] == 1


def test_read_only_local_handoff_checks_live_source_before_completing(team, monkeypatch):
    store, actor, project, _, github, writer, runtime = team
    readonly(store, project)
    monkeypatch.setattr(writer, 'publish_work', poison)
    issue(github, 1, 'Apply discount', ['feature'])
    runtime.sync(project['id'], actor)
    while runtime.process_one():
        pass
    github.values[0]['body'] += '\nAcceptance criteria changed before local delivery.'
    runtime.autonomy.deliver()
    job = next(job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-T01')
    assert job['status'] == 'exception'
    assert not any(item['input'].get('origin_job_id') == job['id'] for item in store.jobs(actor, project['id']))


def test_read_only_ci_failure_creates_local_bug_and_internal_handoff(ci_setup, monkeypatch):
    store, actor, project, _, runner, runtime = ci_setup
    project = readonly(store, project)
    runner.outcome = 'product_bug'
    monkeypatch.setattr(runtime.autonomy.writer, 'publish_bug', poison)
    monkeypatch.setattr(runtime.autonomy.writer, 'publish_work', poison)
    monkeypatch.setattr(runtime.autonomy.ci_writer, 'publish_bug', poison)
    runtime.ci.poll_project(project)
    assert runtime.process_one()
    runtime.autonomy.deliver()
    assert runtime.process_one()
    runtime.autonomy.deliver()
    bug = next(job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-T02')
    assert bug['status'] == 'completed'
    assert bug['input']['ci_source']['id'] == 101
    assert bug['input']['ci_evidence']['jobs'][0]['log']['text'].startswith('NoSuchElement')
    with store.transaction() as db:
        delivery = db.execute('SELECT * FROM deliveries WHERE job_id=?', (bug['id'],)).fetchone()
    assert delivery['effect_kind'] == 'local' and delivery['issue_number'] == 0
    assert json.loads(delivery['result'])['publication'] == 'local'
    receipt = next(item for item in runtime.autonomy.team.receipts(actor)['items'] if item['from_job_id'] == bug['id'])
    assert receipt['target_kind'] == 'dw' and receipt['target'] == 'DW-L01'


def test_read_only_reappointment_does_not_replace_a01_with_attempted_remote_ledger(team):
    store, actor, project, _, github, _, runtime = team
    project = readonly(store, project)
    issue(github, 1, 'Apply discount', ['feature'])
    runtime.next_sync.clear()
    automation = None
    for _ in range(16):
        runtime.tick()
        automation = next((job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-A01'), None)
        if automation:
            break
        runtime.process_one()
    assert automation and automation['status'] == 'queued'
    runtime.automation._ensure(automation, project)
    runtime.automation._save(automation['id'], phase='pushing', remote_effect=False, publication_attempts={'push':1,'pr':0})
    store.commission(actor, project['id'], 'DW-A01', {key:'pm' for key in
                     ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    runtime.autonomy.team.reconcile(store.project(project['id']))
    assert len([job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-A01']) == 1
    receipts = runtime.autonomy.team.receipts(actor)['items']
    assert any(receipt['id'].endswith('-reconcile') and receipt['target_kind'] == 'person' for receipt in receipts)
    assert runtime.automation._load(automation['id'])['publication_attempts']['push'] == 1


def test_read_only_revision_without_requested_changes_waits_for_clarification(execution, monkeypatch):
    store, actor, project, job, repository, coder, executor = execution
    project = readonly(store, project)
    for name in ('push','publish_pr','revise_pr'):
        monkeypatch.setattr(repository, name, poison)
    result = executor.execute(job, job['input'], project)
    assert store.finish(job['id'], job['claim_token'], result)
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'revise', 'Add boundary coverage', 1)
    current = store.claim()
    blocked = executor.execute(current, current['input'], project)
    assert blocked['missing_information']
    assert blocked['execution']['phase'] == 'blocked'
    assert store.finish(job['id'], current['claim_token'], blocked)
    note = 'Add zero boundary case explicitly.'
    executor.prepare_retry(actor, job['id'], note)
    store.retry(actor, job['id'], note)
    generate = coder.run
    def boundary(*args, **kwargs):
        patch = generate(*args, **kwargs)
        if note in kwargs.get('feedback',''):
            patch['changes'][0]['content'] += '\ndef test_zero_boundary():\n    assert 0 == 0\n'
        return patch
    monkeypatch.setattr(coder, 'run', boundary)
    current = store.claim()
    repaired = executor.execute(current, current['input'], project)
    assert repaired['execution']['phase'] == 'local_completed'
    assert repaired['execution']['test_status'] == 'passed'
    assert note in coder.calls[-1]['feedback']
    assert repaired['execution']['commit_sha'] != result['execution']['commit_sha']


def test_read_only_intake_does_not_replace_direct_a01_attempted_remote_ledger(team):
    store, actor, project, _, github, _, runtime = team
    project = readonly(store, project)
    issue(github, 1, 'Automate discount', ['dw:a01','dw:approved-testcase'])
    runtime.sync(project['id'], actor)
    automation = next(job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-A01')
    runtime.automation._ensure(automation, project)
    runtime.automation._save(automation['id'], phase='pushing', remote_effect=False, publication_attempts={'push':1,'pr':0})
    store.commission(actor, project['id'], 'DW-A01', {key:'pm' for key in
                     ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    runtime.sync(project['id'], actor)
    assert len([job for job in store.jobs(actor, project['id']) if job['worker_id'] == 'DW-A01']) == 1
    assert runtime.automation._load(automation['id'])['publication_attempts']['push'] == 1
