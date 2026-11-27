import threading

import pytest

from app.runtime import Runtime
from app.store import DomainError, Store


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path / 'runtime.sqlite3')
    store.add_user('admin', 'Admin', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'token')
    actor = store.authenticate('token')
    project = store.create_project(actor, {'name': 'Pilot', 'repo': 'org/repo', 'framework_notes': 'Playwright', 'auto_sync': False})
    appointments = {key: 'admin' for key in ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')}
    store.commission(actor, project['id'], 'DW-T01', appointments)
    return store, actor, project, appointments


class GitHub:
    def __init__(self):
        self.values = [{'number': 1, 'title': 'Story', 'body': 'AC-1: Login succeeds', 'url': 'https://github.com/org/repo/issues/1', 'updated_at': '2026-11-23', 'labels': ['dw:t01']}]

    def issues(self, repo):
        return self.values


@pytest.mark.parametrize('removal', ['closed', 'label'])
def test_removed_issue_routing_revokes_open_work_and_readdition_recreates(setup, removal):
    store, actor, project, _ = setup
    github = GitHub()
    runtime = Runtime(store, github=github)
    runtime.sync(project['id'], actor)
    first = store.jobs(actor, project['id'])[0]
    original = github.values
    github.values = [] if removal == 'closed' else [{**original[0], 'labels': []}]
    runtime.sync(project['id'], actor)
    assert store.detail(actor, first['id'])['job']['status'] == 'superseded'
    github.values = original
    assert runtime.sync(project['id'], actor)['created'] == 1
    assert runtime.sync(project['id'], actor)['created'] == 0


def test_recommission_and_framework_change_can_ingest_unchanged_issue(setup):
    store, actor, project, appointments = setup
    runtime = Runtime(store, github=GitHub())
    assert runtime.sync(project['id'], actor)['created'] == 1
    store.commission(actor, project['id'], 'DW-T01', appointments)
    assert runtime.sync(project['id'], actor)['created'] == 1
    store.update_project(actor, project['id'], {'name':'Pilot', 'repo':'org/repo', 'framework_notes':'Cypress', 'auto_sync':False})
    assert runtime.sync(project['id'], actor)['created'] == 1


def test_binding_change_during_sync_rejects_old_repo_results(setup):
    store, actor, project, _ = setup
    class DelayedGitHub(GitHub):
        def issues(self, repo):
            store.update_project(actor, project['id'], {'name':'Pilot','repo':'org/new','framework_notes':'Playwright','auto_sync':False})
            return self.values
    with pytest.raises(DomainError) as error:
        Runtime(store, github=DelayedGitHub()).sync(project['id'], actor)
    assert error.value.status == 409
    assert store.jobs(actor, project['id']) == []


def test_graceful_shutdown_requeues_cancelled_claim(setup):
    store, actor, project, _ = setup
    class Runner:
        def run(self, *args, **kwargs):
            runtime.stop()
            raise RuntimeError('Codex run cancelled.')
    runtime = Runtime(store, runner=Runner(), github=GitHub())
    runtime.sync(project['id'], actor)
    runtime.process_one()
    assert store.jobs(actor, project['id'])[0]['status'] == 'queued'


def test_metadata_change_is_idempotent_and_rename_keeps_claim(setup):
    store, actor, project, _ = setup
    github = GitHub()
    runtime = Runtime(store, github=github)
    runtime.sync(project['id'], actor)
    github.values[0]['updated_at'] = '2026-11-24'
    assert runtime.sync(project['id'], actor)['created'] == 0
    claimed = store.claim()
    cancellation = threading.Event()
    runtime.current = (claimed, cancellation)
    store.update_project(actor, project['id'], {'name':'Renamed','repo':'org/repo','framework_notes':'Playwright','auto_sync':True})
    runtime.cancel(project['id'])
    assert not cancellation.is_set()


def test_github_approval_label_cannot_be_overridden_locally(setup):
    store, actor, project, _ = setup
    store.update_project(actor, project['id'], {**project, 'github_mode': 'read_write'})
    runtime = Runtime(store, github=GitHub())
    runtime.sync(project['id'], actor)
    job = store.claim()
    store.finish(job['id'], job['claim_token'], {'summary':'Need input','markdown':'Missing approval','missing_information':['approval'],'evidence':[]})
    with pytest.raises(DomainError) as error:
        store.retry(actor, job['id'], 'I approved it', approved_testcase=True)
    assert error.value.status == 422


def test_source_revert_after_completed_generation_revokes_current_work(setup):
    store, actor, project, _ = setup
    github = GitHub()
    runtime = Runtime(store, github=github)
    runtime.sync(project['id'], actor)
    first = store.claim()
    store.finish(first['id'], first['claim_token'], {'summary':'A','markdown':'A','missing_information':[],'evidence':[]})
    artifact = store.detail(actor, first['id'])['artifacts'][0]
    store.review(actor, first['id'], artifact['id'], 'approve', '', 1)
    store.complete(actor, first['id'], 'Applied A', 1)
    github.values[0]['body'] = 'AC-2: changed requirement'
    runtime.sync(project['id'], actor)
    second = store.jobs(actor, project['id'])[0]
    github.values[0]['body'] = 'AC-1: Login succeeds'
    assert runtime.sync(project['id'], actor)['created'] == 1
    assert store.detail(actor, second['id'])['job']['status'] == 'superseded'


def test_paused_assignment_still_invalidates_changed_source(setup):
    store, actor, project, _ = setup
    github = GitHub()
    runtime = Runtime(store, github=github)
    runtime.sync(project['id'], actor)
    first = store.claim()
    store.finish(first['id'], first['claim_token'], {'summary':'A','markdown':'A','missing_information':[],'evidence':[]})
    store.worker_state(actor, project['id'], 'DW-T01', 'paused')
    github.values[0]['body'] = 'AC-2: changed requirement'
    runtime.sync(project['id'], actor)
    assert store.detail(actor, first['id'])['job']['status'] == 'superseded'
    store.worker_state(actor, project['id'], 'DW-T01', 'active')
    assert runtime.sync(project['id'], actor)['created'] == 1
