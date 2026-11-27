from datetime import datetime,timezone
from app.store import Store
from app.runtime import Runtime


def test_reporting_sees_new_work_in_same_monitoring_turn(tmp_path):
    store=Store(tmp_path/'state.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'token')
    actor=store.authenticate('token')
    project=store.create_project(actor,{'name':'Team','repo':'org/repo','auto_sync':True})
    for worker in ('DW-T01','DW-P01'):
        store.commission(actor,project['id'],worker,{k:'pm' for k in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    class GitHub:
        def issues(self,repo):
            stamp=datetime.now(timezone.utc).isoformat()
            return [{'number':1,'title':'Requirement','body':'AC-1 test','labels':['dw:t01'],
                     'url':'https://github.com/org/repo/issues/1','created_at':stamp,'updated_at':stamp}]
    runtime=Runtime(store,github=GitHub())
    runtime.tick()
    report=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-P01')
    assert report['input']['work_status']['total']==1
    assert report['input']['work_status']['counts']['working']==1
