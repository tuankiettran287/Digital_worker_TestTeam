"""User-friendly repo inputs must become strict identifiers before any adapter call."""

import json

import pytest
from fastapi.testclient import TestClient

from app.connectors import GitHubClient
from app.main import create_app
from app.store import DomainError, Store
from app.worker_cli import ProjectConfigurationStore, configure_project
from app.employees import EmployeeOffice
from app.roles import build_prompt


@pytest.mark.parametrize('value', [
    'QTrieu0610/tieru-agent',
    'https://github.com/QTrieu0610/tieru-agent',
    'https://github.com/QTrieu0610/tieru-agent/',
    'https://github.com/QTrieu0610/tieru-agent.git',
    'https://github.com/QTrieu0610/tieru-agent.git/',
    ' https://github.com/QTrieu0610/tieru-agent ',
    'https://github.com/QTrieu0610/tieru-agent?tab=readme-ov-file#readme',
    'git@github.com:QTrieu0610/tieru-agent.git',
    'ssh://git@github.com/QTrieu0610/tieru-agent.git',
])
def test_repository_input_normalizes_to_owner_repo(value):
    assert GitHubClient.normalize_repo(value) == 'QTrieu0610/tieru-agent'


@pytest.mark.parametrize('value', [
    'https://github.com.untrusted.example/owner/repo',
    'https://untrusted.example/owner/repo',
    'https://token@github.com/owner/repo',
    'https://github.com:444/owner/repo',
    'https://github.com/owner/repo/issues/1',
    'https://github.com/owner/repo/tree/main',
    'https://github.com/owner/..',
    'https://github.com/owner/repo%2Fother',
    'git@untrusted.example:owner/repo.git',
    'ssh://password@github.com/owner/repo.git',
    'owner/repo\nother/repo',
])
def test_repository_input_rejects_ambiguous_or_credential_urls(value):
    with pytest.raises(ValueError):
        GitHubClient.normalize_repo(value)


def owner(store):
    store.add_user('owner', 'Owner', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'local-test-token')
    return store.authenticate('local-test-token')


def test_project_defaults_read_only_and_mode_change_invalidates_pending_job(tmp_path):
    store = Store(tmp_path / 'state.sqlite3')
    actor = owner(store)
    project = store.create_project(actor, {'name': 'Testing', 'repo': 'org/repo'})
    assert project['github_mode'] == 'read_only'
    appointment = {k: actor['id'] for k in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-T01', appointment)
    job = store.enqueue(project['id'], 'DW-T01', 'Tests', {}, 'manual', 'test', '1', '', actor['id'])
    changed = store.update_project(actor, project['id'], {**project, 'github_mode': 'read_write'})
    assert changed['github_mode'] == 'read_write' and changed['version'] == project['version'] + 1
    assert store.detail(actor, job['id'])['job']['status'] == 'superseded'
    with pytest.raises(DomainError):
        store.create_project(actor, {'name': 'Invalid', 'github_mode': 'unrestricted'})


def test_ui_create_and_update_url_save_canonical_repo_without_remote_access(tmp_path):
    app = create_app(data_dir=tmp_path, background=False, ui_demo=True)
    with TestClient(app) as client:
        token = (tmp_path / 'bootstrap-token.txt').read_text()
        client.post('/api/login', json={'token': token}).raise_for_status()
        values = {'name': 'Testing', 'repo': 'https://github.com/QTrieu0610/tieru-agent.git', 'auto_sync': False}
        response = client.post('/api/projects', json=values)
        assert response.status_code == 200, response.text
        project = response.json()
        assert project['repo'] == 'QTrieu0610/tieru-agent' and project['github_mode'] == 'read_only'
        values['repo'] = 'QTrieu0610/tieru-agent'
        changed = client.patch('/api/projects/' + project['id'], json=values)
        assert changed.status_code == 200
        assert changed.json()['version'] == project['version']
        assert client.post('/api/projects', json={**values, 'repo': 'https://untrusted.example/owner/repo'}).status_code == 422


def test_cli_configuration_accepts_url_and_stores_read_only(tmp_path):
    store = ProjectConfigurationStore(tmp_path / 'state.sqlite3')
    actor = owner(store)
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'name': 'Testing', 'repo': 'https://github.com/QTrieu0610/tieru-agent', 'auto_sync': False}))
    result = configure_project(store, actor, config)
    assert result['repo'] == 'QTrieu0610/tieru-agent'
    assert result['github_mode'] == 'read_only'


def test_existing_project_migrates_to_read_only_without_losing_identity(tmp_path):
    path = tmp_path / 'state.sqlite3'
    store = Store(path)
    actor = owner(store)
    project = store.create_project(actor, {'name': 'Existing', 'repo': 'org/repo', 'github_mode': 'read_write'})
    with store.transaction() as db:
        db.execute('ALTER TABLE projects DROP COLUMN github_mode')
    migrated = Store(path).project(project['id'], actor)
    assert migrated['github_mode'] == 'read_only'
    assert migrated['repo'] == project['repo'] and migrated['name'] == project['name']


def test_read_only_employee_context_grants_local_testing_without_publication(tmp_path):
    store = Store(tmp_path / 'state.sqlite3')
    actor = owner(store)
    project = store.create_project(actor, {'name': 'Local testing', 'repo': 'org/repo'})
    appointment = {key: actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-A01', appointment)
    job = store.enqueue(project['id'], 'DW-A01', 'Local automation', {'approved_testcase': True}, 'manual', 'test', 'v1', '', actor['id'])
    context = EmployeeOffice(store).context(job)
    assert context['github_mode'] == 'read_only'
    assert 'run_project_checks' in context['delegated_actions']
    assert not set(context['delegated_actions']).intersection({'push_worker_branch','open_pull_request','publish_work_result','normalize_bug_on_github'})
    assert 'GITHUB CHỈ ĐỌC' in build_prompt('DW-A01', {'employee_context': context})


@pytest.mark.parametrize('mode', ['read_only', 'read_write'])
def test_github_testcase_can_be_approved_in_workspace_only_in_read_only_mode(tmp_path, mode):
    store = Store(tmp_path / 'state.sqlite3')
    actor = owner(store)
    project = store.create_project(actor, {'name': 'Testing', 'repo': 'org/repo', 'github_mode': mode})
    store.commission(actor, project['id'], 'DW-A01', {key: actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    job = store.enqueue(project['id'], 'DW-A01', 'Test discount', {'body': 'TC-1 expected90', 'approved_testcase': False}, 'github', 'org/repo#1', 'v1', 'https://github.com/org/repo/issues/1', actor['id'])
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary': 'Need approval', 'markdown': 'Approval missing', 'evidence': [], 'missing_information': ['Approval']})
    if mode == 'read_write':
        with pytest.raises(DomainError):
            store.retry(actor, job['id'], 'I reviewed TC-1, expected90.', approved_testcase=True)
    else:
        store.retry(actor, job['id'], 'I reviewed TC-1, expected90.', approved_testcase=True)
        updated = store.detail(actor, job['id'])['job']
        assert updated['status'] == 'queued' and updated['input']['approved_testcase']
        approval = updated['input']['testcase_approval']
        assert approval['kind'] == 'work_assigner_confirmation' and approval['actor_id'] == actor['id']
        assert approval['source_fingerprint'] == job['source_fingerprint']


def test_legacy_github_retry_does_not_invent_workspace_approval(tmp_path):
    store = Store(tmp_path / 'state.sqlite3')
    actor = owner(store)
    project = store.create_project(actor, {'name': 'Legacy', 'repo': 'org/repo', 'github_mode': 'read_write'})
    store.commission(actor, project['id'], 'DW-A01', {key: actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    job = store.enqueue(project['id'], 'DW-A01', 'Approved on GitHub', {'approved_testcase': True}, 'github', 'org/repo#1', 'v1', 'https://github.com/org/repo/issues/1', actor['id'])
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary': 'Need data', 'markdown': 'Data missing', 'evidence': [], 'missing_information': ['Data']})
    store.retry(actor, job['id'], 'Added data', approved_testcase=True)
    payload = store.detail(actor, job['id'])['job']['input']
    assert payload['approved_testcase'] is True
    assert 'testcase_approval' not in payload
