"""Dashboard uses scoped persisted work; UI demo cannot submit email."""
import json

from fastapi.testclient import TestClient
import pytest

from app.main import create_app


@pytest.fixture
def office(tmp_path, monkeypatch):
    monkeypatch.setenv('DW_MAIL_MODE', 'disabled')
    monkeypatch.delenv('DW_UI_DEMO', raising=False)
    app = create_app(data_dir=tmp_path, background=False)
    with TestClient(app) as client:
        token = (tmp_path/'bootstrap-token.txt').read_text().strip()
        client.post('/api/login', json={'token': token}).raise_for_status()
        project = client.post('/api/projects', json={'name':'Release team','repo':'org/release','auto_sync':False}).json()
        appointment = {key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
        client.post(f"/api/projects/{project['id']}/workers/DW-T01/commission", json=appointment).raise_for_status()
        yield app, client, project


def enqueue(app, project, key='1', kind='manual'):
    return app.state.store.enqueue(project['id'], 'DW-T01', 'Check acceptance criteria '+key,
        {'body':'AC-1'}, kind, key, 'v1', '', 'admin')


def test_empty_dashboard_has_no_invented_work_and_requires_authentication(office):
    app, client, project = office
    result = client.get('/api/dashboard').json()
    assert result['cases'] == []
    assert result['summary']['open_cases'] == 0
    assert result['summary']['total_jobs'] == 0
    assert len(result['employees']) == 7
    assert result['summary']['active_employees'] == 1
    assert result['mode'] == {'ui_demo':False, 'mail_enabled':False, 'mail_mode':'disabled'}
    client.post('/api/logout')
    assert client.get('/api/dashboard').status_code == 401


def test_dashboard_reconciles_cases_and_excludes_samples(office):
    app, client, project = office
    real = enqueue(app, project)
    sample = enqueue(app, project, 'legacy', 'sample')
    with app.state.store.transaction() as db:
        app.state.store.audit(db, project['id'], real['id'], 'DW-T01', 'work_exception',
            {'message':'password=synthetic-sensitive-value', 'token':'should-never-appear'})
    result = client.get('/api/dashboard', params={'project_id':project['id']}).json()
    assert result['selected_project_id'] == project['id']
    assert result['summary']['total_jobs'] == 1
    assert result['summary']['open_cases'] == 1
    assert len(result['cases']) == 1
    assert result['cases'][0]['current_worker_id'] == 'DW-T01'
    assert result['cases'][0]['current_job_id'] == real['id']
    assert 'synthetic-sensitive-value' not in json.dumps(result)
    assert 'should-never-appear' not in json.dumps(result)
    assert all(event['job_id'] != sample['id'] for event in result['activity'])


def test_dashboard_is_project_scoped_and_counts_all_rows_beyond_visible_limit(office):
    app, client, first = office
    second = client.post('/api/projects', json={'name':'Hidden team', 'repo':'org/hidden','auto_sync':False}).json()
    with app.state.store.transaction() as db:
        app.state.store.audit(db, second['id'], None, 'other-owner', 'discovery_error', {'message':'Do not disclose'})
    app.state.store.add_user('viewer','Viewer',['validator'],[first['id']],'scoped-token')
    for index in range(105):
        enqueue(app, first, str(index))
    headers = {'Authorization':'Bearer scoped-token'}
    result = client.get('/api/dashboard', headers=headers).json()
    assert [project['id'] for project in result['projects']] == [first['id']]
    assert result['summary']['total_jobs'] == 105
    assert result['summary']['open_cases'] == 105
    assert len(result['cases']) == 100
    assert len(result['activity']) <= 30
    assert 'Hidden team' not in json.dumps(result)
    assert 'Do not disclose' not in json.dumps(result)
    assert client.get('/api/dashboard', params={'project_id':second['id']}, headers=headers).status_code == 403


def test_case_verification_and_reopen_are_available_in_ui_and_respect_responsibility(office):
    app, client, project = office
    job = enqueue(app, project)
    with app.state.store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?", (job['id'],))
    result = client.get('/api/dashboard').json()
    case = result['cases'][0]
    assert case['state'] == 'awaiting_verification'
    assert case['can_verify'] is True
    path = '/api/cases/'+case['id']
    detail = client.get(path).json()
    assert detail['steps'][0]['job_id'] == job['id']
    assert client.post(path+'/verify', json={'note':'Validated', 'evidence':[]}).status_code == 422
    app.state.store.add_user('other','Other validator',['validator'],[project['id']],'other-token')
    other = {'Authorization':'Bearer other-token'}
    assert client.post(path+'/verify',json={'note':'Validated','evidence':['CI run 1']},headers=other).status_code == 403
    client.post(path+'/verify', json={'note':'Acceptance verified', 'evidence':['CI run 1']}).raise_for_status()
    after = client.get('/api/dashboard').json()['cases'][0]
    assert after['state'] == 'verified' and after['can_reopen'] is True
    client.post(path+'/reopen', json={'note':'Regression discovered'}).raise_for_status()
    assert client.get(path).json()['case']['state'] == 'awaiting_verification'
    outsider = {'id':'outsider','roles':['validator'],'projects':['different']}
    app.state.store.add_user(outsider['id'], 'Outsider', outsider['roles'], outsider['projects'], 'outsider-token')
    assert client.get(path, headers={'Authorization':'Bearer outsider-token'}).status_code == 403


def test_cannot_verify_case_with_unfinished_work(office):
    app, client, project = office
    enqueue(app, project)
    case = client.get('/api/dashboard').json()['cases'][0]
    assert case['can_verify'] is False
    assert client.post('/api/cases/'+case['id']+'/verify',json={'note':'Claim done','evidence':['Not enough']}).status_code == 409


@pytest.mark.parametrize('explicit', [None, True])
def test_ui_demo_forces_mail_off_even_when_environment_enables_transport(tmp_path, monkeypatch, explicit):
    monkeypatch.setenv('DW_MAIL_MODE','spool')
    monkeypatch.setenv('DW_MAIL_FROM','office@example.test')
    monkeypatch.setenv('DW_MAIL_SPOOL_DIR', str(tmp_path/'must-not-write'))
    monkeypatch.setenv('DW_UI_DEMO','1')
    app = create_app(data_dir=tmp_path, background=False, ui_demo=explicit)
    assert app.state.runtime.notifications.config.mode == 'disabled'
    with TestClient(app) as client:
        token = (tmp_path/'bootstrap-token.txt').read_text().strip()
        client.post('/api/login',json={'token':token}).raise_for_status()
        result = client.get('/api/dashboard').json()
        assert result['mode'] == {'ui_demo':True,'mail_enabled':False,'mail_mode':'disabled'}
        health = client.get('/api/health').json()
        assert health['ui_demo'] is True and health['mail_enabled'] is False
        assert app.state.store.projects(app.state.store.authenticate(token)) == []
        store = app.state.store
        actor = store.authenticate(token)
        project = store.create_project(actor, {'name':'Mail-off proof','repo':'org/release'})
        store.commission(actor, project['id'], 'DW-T01', {key:'admin' for key in
            ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
        store.set_email(actor, 'admin', 'assigned@example.test')
        job = enqueue(app, project)
        claim = store.claim()
        store.finish(job['id'], claim['claim_token'], {'summary':'Need acceptance details',
            'markdown':'Missing AC-2','missing_information':['AC-2'],'evidence':[]})
        app.state.runtime.notifications.tick()
        assert app.state.runtime.notifications.status(actor)['counts'] == {'waiting_configuration':1}
        assert not (tmp_path/'must-not-write').exists()
