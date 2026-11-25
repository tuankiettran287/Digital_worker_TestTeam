from concurrent.futures import ThreadPoolExecutor

import pytest

from app.store import DomainError, Store


@pytest.fixture
def system(tmp_path):
    store = Store(tmp_path / 'test.sqlite3')
    store.add_user('pm', 'PM', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'test-token')
    actor = store.authenticate('test-token')
    project = store.create_project(actor, {'name': 'Pilot', 'repo': '', 'framework_notes': 'Playwright TypeScript', 'auto_sync': False})
    appointments = {key: 'pm' for key in ('business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner')}
    store.commission(actor, project['id'], 'DW-T01', {**appointments, 'sla_hours': 4})
    return store, actor, project


def enqueue(system, version='1'):
    store, actor, project = system
    return store.enqueue(project['id'], 'DW-T01', 'Story', {'title': 'Story', 'body': 'AC: login succeeds'}, 'github', 'repo#1', version, 'https://github.com/org/repo/issues/1', actor['id'])


def finish(system, job):
    store, _, _ = system
    claimed = store.claim()
    assert claimed['id'] == job['id']
    return store.finish(job['id'], claimed['claim_token'], {'summary': 'Ready', 'markdown': 'Draft', 'missing_information': [], 'evidence': ['issue#1']})


def test_business_key_is_atomic_and_durable(system):
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: enqueue(system), range(3)))
    assert len({job['id'] for job in results}) == 1
    store, actor, project = system
    assert len(store.jobs(actor, project['id'])) == 1
    claimed = store.claim()
    assert claimed
    assert store.claim() is None
    assert store.recover_interrupted() == 1
    assert store.claim()['id'] == claimed['id']


def test_review_is_versioned_atomic_and_requires_handoff(system):
    job = enqueue(system)
    finish(system, job)
    store, actor, _ = system
    detail = store.detail(actor, job['id'])
    artifact = detail['artifacts'][0]
    with pytest.raises(DomainError):
        store.complete(actor, job['id'], 'Done', 2)
    def review():
        try:
            store.review(actor, job['id'], artifact['id'], 'approve', '', 3)
            return True
        except DomainError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda _: review(), range(2))) == 1
    store.complete(actor, job['id'], 'Tester copied reviewed cases into test management.', 2)
    assert store.detail(actor, job['id'])['job']['status'] == 'completed'


def test_new_source_invalidates_old_approval(system):
    old = enqueue(system)
    finish(system, old)
    store, actor, _ = system
    artifact = store.detail(actor, old['id'])['artifacts'][0]
    store.review(actor, old['id'], artifact['id'], 'approve', '', 1)
    new = enqueue(system, '2')
    assert new['id'] != old['id']
    assert store.detail(actor, old['id'])['job']['status'] == 'superseded'
    with pytest.raises(DomainError):
        store.complete(actor, old['id'], 'Old source', 1)


def test_pause_prevents_claim_and_old_result(system):
    job = enqueue(system)
    store, actor, project = system
    claimed = store.claim()
    store.worker_state(actor, project['id'], 'DW-T01', 'paused')
    assert not store.finish(job['id'], claimed['claim_token'], {'summary': 'x', 'markdown': 'x', 'missing_information': [], 'evidence': []})
    assert store.claim() is None
    store.worker_state(actor, project['id'], 'DW-T01', 'active')
    assert store.claim()['id'] == job['id']


def test_project_scope_and_commissioning(system):
    store, actor, project = system
    store.add_user('outsider', 'Other team', ['owner', 'validator'], ['other'], 'other-token')
    outsider = store.authenticate('other-token')
    with pytest.raises(DomainError) as error:
        store.jobs(outsider, project['id'])
    assert error.value.status == 403
    with pytest.raises(DomainError):
        store.commission(actor, project['id'], 'DW-A02', {'business_owner': 'pm'})
    job = enqueue(system)
    finish(system, job)
    artifact = store.detail(actor, job['id'])['artifacts'][0]
    with pytest.raises(DomainError):
        store.review(outsider, job['id'], artifact['id'], 'approve', '', 0)


def test_revision_and_supplement_keep_history(system):
    job = enqueue(system)
    finish(system, job)
    store, actor, _ = system
    artifact = store.detail(actor, job['id'])['artifacts'][0]
    store.review(actor, job['id'], artifact['id'], 'revise', 'Add a negative case', 2)
    finish(system, job)
    detail = store.detail(actor, job['id'])
    assert [item['version'] for item in detail['artifacts']] == [1, 2]
    assert detail['job']['feedback'] == 'Add a negative case'
    assert detail['artifacts'][0]['decision'] == 'revise'

