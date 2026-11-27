from fastapi.testclient import TestClient

from app.main import create_app


def test_authenticated_project_workflow(tmp_path):
    app = create_app(data_dir=tmp_path, background=False)
    with TestClient(app) as client:
        assert client.get('/api/projects').status_code == 401
        token = (tmp_path / 'bootstrap-token.txt').read_text().strip()
        assert client.post('/api/login', json={'token': token}).status_code == 200
        project = client.post('/api/projects', json={'name': 'Payment', 'repo': '', 'framework_notes': '', 'auto_sync': False}).json()
        assert project['id']
        assert len(client.get(f"/api/projects/{project['id']}/workers").json()) == 7
        assert client.post(f"/api/projects/{project['id']}/sync").status_code == 422
        assert client.post(f"/api/projects/{project['id']}/jobs", json={'worker_id': 'DW-T01', 'title': 'Task', 'body': 'AC: Example'}).status_code == 409
        assert client.post('/api/logout').status_code == 200
        assert client.get('/api/projects').status_code == 401


def test_origin_protection(tmp_path):
    with TestClient(create_app(data_dir=tmp_path, background=False)) as client:
        response = client.post('/api/login', json={'token': 'anything'}, headers={'origin': 'https://untrusted.example'})
        assert response.status_code == 403


def test_automatic_setup_defaults_and_notification_scope(tmp_path):
    app = create_app(data_dir=tmp_path, background=False)
    with TestClient(app) as client:
        token = (tmp_path / 'bootstrap-token.txt').read_text().strip()
        client.post('/api/login',json={'token':token}).raise_for_status()
        project = client.post('/api/projects',json={'name':'Future project'}).json()
        assert project['auto_sync'] is True
        assert project['repo']==''
        assert project['bug_autopublish'] is True
        assert project['bug_handoff_target']=='DW-L01'
        with app.state.store.transaction() as db:
            app.state.store.audit(db,project['id'],None,'monitor','discovery_error',{'message':'Connection needs attention'})
        notifications = client.get('/api/notifications').json()
        event_id = notifications['items'][0]['id']
        assert notifications['unread']==1
        app.state.store.add_user('other','Other project PM',['owner','assigner'],['other-project'],'other-token')
        client.post('/api/login',json={'token':'other-token'}).raise_for_status()
        assert client.get('/api/notifications').json()=={'items':[],'unread':0}
        assert client.post(f'/api/notifications/{event_id}/read').status_code==403
        client.post('/api/login',json={'token':token}).raise_for_status()
        assert client.post(f'/api/notifications/{event_id}/read').status_code==200
        assert client.get('/api/notifications').json()['unread']==0


def test_background_service_discovers_and_hands_off_without_work_commands(tmp_path):
    import time
    from datetime import datetime, timezone
    from app.samples import SAMPLES

    class GitHub:
        def issues(self,repo):
            return [{**SAMPLES['DW-T02'],'number':3,'labels':['bug'],'url':'https://github.com/org/repo/issues/3',
                     'updated_at':datetime.now(timezone.utc).isoformat(),'created_at':datetime.now(timezone.utc).isoformat()}]
    class Runner:
        def run(self,worker_id,payload,**kwargs):
            return {'summary':'Standardized sample bug','markdown':'Expected 90, actual 100 after refresh.','missing_information':[],'evidence':[payload.get('url','local')]}
    class Writer:
        calls = 0
        def publish_bug(self,**values):
            values['before_write']()
            self.calls += 1
            return {'url':values['expected_source']['url'],'body_applied':True,'assignee':values['target'],'operation_id':values['operation_id']}
    writer = Writer()
    with TestClient(create_app(data_dir=tmp_path,background=True,runner=Runner(),github=GitHub(),writer=writer)) as client:
        client.post('/api/login',json={'token':(tmp_path/'bootstrap-token.txt').read_text().strip()}).raise_for_status()
        project = client.post('/api/projects',json={'name':'Autonomous team','repo':'org/repo','github_mode':'read_write','monitor_interval_seconds':10}).json()
        appointments = {key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
        for worker_id in ('DW-T02','DW-L01'):
            client.post(f"/api/projects/{project['id']}/workers/{worker_id}/commission",json=appointments).raise_for_status()
        deadline = time.monotonic()+12
        while time.monotonic()<deadline:
            jobs = client.get(f"/api/projects/{project['id']}/jobs").json()
            if any(job['worker_id']=='DW-T02' and job['status']=='completed' for job in jobs):
                break
            time.sleep(0.1)
        assert writer.calls==1
        assert any(job['source_kind']=='handoff' and job['worker_id']=='DW-L01' for job in jobs)
