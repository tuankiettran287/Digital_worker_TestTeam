import pytest

from app.employees import EmployeeOffice
from app.store import DomainError, Store


def setup_office(tmp_path):
    store = Store(tmp_path / 'employees.sqlite3')
    store.add_user('pm', 'PM', ['owner','assigner','validator','technical'], ['*'], 'pm-token')
    actor = store.authenticate('pm-token')
    office = EmployeeOffice(store)
    project = store.create_project(actor, {'name':'Project A','repo':'','framework_notes':'Playwright','auto_sync':False})
    appointments = {key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-T01', appointments)
    return store, actor, office, project, appointments


def test_identity_is_stable_across_project_assignments(tmp_path):
    store, actor, office, project, appointments = setup_office(tmp_path)
    other = store.create_project(actor, {'name':'Project B','repo':'','framework_notes':'','auto_sync':False})
    store.commission(actor, other['id'], 'DW-T01', appointments)
    office.update(actor, 'DW-T01', {'name':'DW Test Designer','mission':'Own test design quality and handoff.'})
    person = office.detail(actor, 'DW-T01')
    assert len(person['assignments']) == 2
    assert person['name'] == 'DW Test Designer'
    assert person['state'] == 'available'
    assert len(office.list(actor)) == 7


def test_day_plan_and_approved_context_are_persistent_and_scoped(tmp_path):
    store, actor, office, project, _ = setup_office(tmp_path)
    job = store.enqueue(project['id'], 'DW-T01', 'Design login', {'title':'Login','body':'AC: valid account signs in'}, 'manual', '1', '1', '', 'pm')
    plan = office.plan(actor, 'DW-T01')
    assert plan['commitments'][0]['job_id'] == job['id']
    assert EmployeeOffice(store).detail(actor, 'DW-T01')['latest_plan']['day'] == plan['day']
    claimed = store.claim()
    store.finish(job['id'], claimed['claim_token'], {'summary':'Use synthetic accounts for login tests','markdown':'Cases','missing_information':[],'evidence':[]})
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    assert office.context(claimed)['approved_knowledge'] == []
    store.review(actor, job['id'], artifact['id'], 'approve', '', 3)
    assert office.context(claimed)['approved_knowledge'][0]['summary'] == 'Use synthetic accounts for login tests'
    store.add_user('other', 'Other PM', ['owner'], ['other-project'], 'other-token')
    outsider = store.authenticate('other-token')
    view = office.detail(outsider, 'DW-T01')
    assert view['assignments'] == []
    assert view['commitments'] == []
    assert view['approved_knowledge'] == []
    assert not view['can_edit_profile']
    with pytest.raises(DomainError):
        office.update(outsider, 'DW-T01', {'name':'Changed','mission':'Changed'})


def test_context_tracks_effective_reviewer_and_immutable_artifact_versions(tmp_path):
    store, actor, office, project, appointments = setup_office(tmp_path)
    store.add_user('backup', 'Backup', ['validator'], [project['id']], 'backup-token')
    store.commission(actor, project['id'], 'DW-T01', {**appointments, 'backup_validator':'backup'})
    job = store.enqueue(project['id'], 'DW-T01', 'Login', {'body':'AC login'}, 'manual', 'login', '1', '', 'pm')
    first = store.claim()
    context = office.context(first)
    store.capture_context(first['id'], first['claim_token'], context)
    result = {'summary':'Login tests','markdown':'Cases','missing_information':[],'evidence':[]}
    store.finish(first['id'], first['claim_token'], result)
    with store.transaction() as db:
        db.execute("UPDATE jobs SET due_at='2000-01-01' WHERE id=?", (job['id'],))
    store.escalate_due()
    backup = store.authenticate('backup-token')
    first_artifact = store.detail(backup, job['id'])['artifacts'][0]
    store.review(backup, job['id'], first_artifact['id'], 'revise', 'Add boundary', 1)
    second = store.claim()
    second_context = office.context(second)
    assert second_context['validator'] == 'backup'
    store.capture_context(second['id'], second['claim_token'], second_context)
    store.finish(second['id'], second['claim_token'], result)
    artifacts = store.detail(actor, job['id'])['artifacts']
    assert artifacts[0]['context']['validator'] == 'pm'
    assert artifacts[1]['context']['validator'] == 'backup'
