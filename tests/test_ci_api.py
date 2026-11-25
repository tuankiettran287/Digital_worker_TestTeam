import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


class GitHub:
    def issues(self, repo):
        return []


class Actions:
    def __init__(self):
        self.value=None

    def runs(self,repo,since,**kwargs):
        return [self.value] if self.value else []

    def run(self,repo,number,**kwargs):
        return self.value

    def snapshot(self,repo,number,attempt,**kwargs):
        return {**self.value,'jobs':[],'jobs_total':0,'logs_omitted':0}


class Runner:
    def run(self,worker,payload,**kwargs):
        return {'summary':'Runner không khởi động','markdown':'Cần người phụ trách kiểm tra runner.',
                'missing_information':[],'evidence':[payload.get('ci_source',{}).get('url','local')],
                'team_decision':{'outcome':'infrastructure','reason':'Run kết thúc startup_failure.'}}


def login(client,directory):
    client.post('/api/login',json={'token':(directory/'bootstrap-token.txt').read_text().strip()}).raise_for_status()


@pytest.mark.parametrize('policy',[{'enabled':'yes'},{'workflow_ids':[True]},{'workflow_ids':[-1]},
                                   {'workflow_ids':['7']},{'other':True}])
def test_invalid_actions_configuration_is_rejected(tmp_path,policy):
    with TestClient(create_app(data_dir=tmp_path,background=False,github=GitHub())) as client:
        login(client,tmp_path)
        assert client.post('/api/projects',json={'name':'CI','actions':policy}).status_code==422


def test_actions_detail_is_authenticated_and_project_scoped(tmp_path):
    app=create_app(data_dir=tmp_path,background=False,github=GitHub())
    with TestClient(app) as client:
        assert client.get('/api/projects/no-project/actions').status_code==401
        login(client,tmp_path)
        project=client.post('/api/projects',json={'name':'CI','actions':{'workflow_ids':[8,7,8]}}).json()
        assert project['actions']=={'enabled':True,'workflow_ids':[7,8]}
        path=f"/api/projects/{project['id']}/actions"
        assert client.get(path).json()['watch']['status']=='waiting'
        app.state.store.add_user('other','Other',['owner'],['other-project'],'other')
        client.post('/api/login',json={'token':'other'}).raise_for_status()
        assert client.get(path).status_code==403


def test_background_service_receives_ci_without_command(tmp_path):
    actions=Actions()
    with TestClient(create_app(data_dir=tmp_path,background=True,github=GitHub(),actions=actions,runner=Runner())) as client:
        login(client,tmp_path)
        project=client.post('/api/projects',json={'name':'Background CI','repo':'org/repo','monitor_interval_seconds':10}).json()
        appointments={key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
        client.post(f"/api/projects/{project['id']}/workers/DW-A02/commission",json=appointments).raise_for_status()
        stamp=datetime.now(timezone.utc).isoformat()
        actions.value={'repo':'org/repo','id':45,'attempt':1,'workflow_id':7,'name':'CI','event':'push','branch':'main',
                       'head_repo':'org/repo','head_sha':'a'*40,'status':'completed','conclusion':'startup_failure',
                       'url':'https://github.com/org/repo/actions/runs/45','created_at':stamp,'updated_at':stamp}
        deadline=time.monotonic()+16
        jobs=[]
        while time.monotonic()<deadline:
            jobs=client.get(f"/api/projects/{project['id']}/jobs").json()
            if any(j['source_kind']=='github_actions' and j['status']=='completed' for j in jobs):
                break
            time.sleep(.1)
        assert len(jobs)==1
        assert jobs[0]['status']=='completed'
        detail=client.get(f"/api/jobs/{jobs[0]['id']}").json()
        assert detail['job']['input']['ci_evidence']['jobs_total']==0
        assert detail['handoffs'][0]['target']=='admin'
