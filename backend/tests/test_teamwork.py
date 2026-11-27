from datetime import datetime, timezone

import pytest

from app.runtime import Runtime
from app.store import Store, DomainError


class GitHub:
    def __init__(self):
        self.values = []

    def issues(self, repo):
        return self.values


class Runner:
    def __init__(self):
        self.review = 'approve'
        self.failure = 'product_bug'
        self.calls = []

    def run(self, worker_id, payload, **kwargs):
        self.calls.append((worker_id, payload))
        outcome = self.failure if worker_id == 'DW-A02' else self.review if payload.get('task_kind') == 'test_case_review' else 'ready'
        return {'summary':worker_id+' result','markdown':'Evidence-based result for '+worker_id, 'missing_information':[],
                'evidence':[payload.get('url') or payload.get('source_url') or 'project backlog'],
                'team_decision':{'outcome':outcome,'reason':'The provided acceptance criteria and findings support this decision.'}}


class Writer:
    def __init__(self):
        self.calls = []

    def publish_bug(self, **values):
        return self._publish('DW-T02', values)

    def publish_work(self, worker_id, **values):
        return self._publish(worker_id, values)

    def _publish(self, worker_id, values):
        values['before_write']()
        self.calls.append((worker_id, values))
        return {'url':values['expected_source']['url'],'body_applied':True,'assignee':values['target'],'operation_id':values['operation_id']}


@pytest.fixture
def team(tmp_path):
    store = Store(tmp_path / 'team.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'token')
    actor = store.authenticate('token')
    project = store.create_project(actor,{'name':'Team pilot','repo':'org/repo','github_mode':'read_write','framework_notes':'Playwright, TypeScript','auto_sync':True,'automation':{'enabled':False}})
    for worker_id in ('DW-T01','DW-T02','DW-L01','DW-M01','DW-A01','DW-A02'):
        store.commission(actor,project['id'],worker_id,{key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    runner,github,writer = Runner(),GitHub(),Writer()
    runtime = Runtime(store,runner=runner,github=github,writer=writer)
    runtime.tick()  # Establish empty baseline without a work command.
    return store,actor,project,runner,github,writer,runtime


def issue(github, number, title, labels):
    timestamp = datetime.now(timezone.utc).isoformat()
    github.values.append({'number':number,'title':title,'body':'Acceptance criteria: discount remains 90 after refresh. Trace at cart.ts:42.',
                          'labels':labels,'created_at':timestamp,'updated_at':timestamp,'url':f'https://github.com/org/repo/issues/{number}'})


def run(runtime, times=35):
    runtime.next_sync.clear()
    for _ in range(times):
        runtime.tick()
        runtime.process_one()


def test_story_is_designed_reviewed_and_automated_without_human_kickoff(team):
    store,actor,project,_,github,writer,runtime = team
    issue(github,1,'Apply discount',['feature'])
    run(runtime)
    jobs = [j for j in store.jobs(actor,project['id']) if j['source_url'].endswith('/1')]
    assert {j['worker_id'] for j in jobs} == {'DW-T01','DW-L01','DW-A01'}
    assert all(j['status']=='completed' for j in jobs)
    automation = next(j for j in jobs if j['worker_id']=='DW-A01')
    assert automation['input']['testcase_approval']['kind']=='peer_review'
    assert automation['input']['approved_testcase'] is True
    assert [w for w,v in writer.calls if v['number']==1] == ['DW-T01','DW-L01','DW-A01']
    receipts = runtime.autonomy.team.receipts(actor)['items']
    human = next(r for r in receipts if r['from_job_id']==automation['id'])
    assert human['target_kind']=='person' and human['target']=='pm'
    assert human['status']=='received' and human['accepted_at'] is None
    assert all(r['status']=='completed' for r in receipts if r['to_job_id'] in {j['id'] for j in jobs})


def test_all_six_workers_finish_their_own_responsibility_and_handoff(team):
    store,actor,project,_,github,writer,runtime = team
    issue(github,1,'Apply discount',['feature'])
    issue(github,2,'Automation test failure at cart.ts:42',['automation-failure'])
    issue(github,3,'Release test strategy',['release'])
    run(runtime,55)
    jobs = store.jobs(actor,project['id'])
    assert {j['worker_id'] for j in jobs if j['status']=='completed'} == {'DW-T01','DW-T02','DW-L01','DW-M01','DW-A01','DW-A02'}
    failure = next(j for j in jobs if j['worker_id']=='DW-A02')
    normalized = next(j for j in jobs if j['worker_id']=='DW-T02')
    assert normalized['input']['origin_job_id']==failure['id']
    assert normalized['source_kind']=='handoff'
    assert any(w=='DW-T02' and v['number']==2 for w,v in writer.calls)
    assert len([w for w,v in writer.calls if v['number']==2])==3
    before = len(writer.calls)
    run(runtime)
    assert len(writer.calls)==before


def test_automation_failure_routes_to_maintenance_without_faking_test_approval(team):
    store,actor,project,runner,github,_,runtime = team
    runner.failure='automation_issue'
    issue(github,2,'Automation test failure',['automation-failure'])
    run(runtime)
    automated = next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A01')
    assert automated['status']=='completed'
    assert automated['input']['automation_maintenance'] is True
    assert not automated['input'].get('approved_testcase')


def test_test_review_rework_stops_at_bounded_rounds_and_escalates(team):
    store,actor,project,runner,github,writer,runtime = team
    runner.review='revise'
    issue(github,1,'Feature discount',['feature'])
    run(runtime,70)
    jobs = [j for j in store.jobs(actor,project['id']) if j['source_url'].endswith('/1')]
    assert not any(j['worker_id']=='DW-A01' for j in jobs)
    assert len(jobs)==6  # Initial design/review and two revised design/review rounds.
    assert all(j['status']=='completed' for j in jobs)
    receipts = [r for r in runtime.autonomy.team.receipts(actor)['items'] if r['source_url'].endswith('/1')]
    assert receipts[0]['target_kind']=='person'
    assert 'vòng' in receipts[0]['reason'].lower()
    assert len([c for c in writer.calls if c[1]['number']==1])==6


def test_ambiguous_review_does_not_approve_automation(team):
    store,actor,project,runner,github,_,runtime = team
    runner.review='ready'
    issue(github,1,'Feature discount',['feature'])
    run(runtime)
    jobs = store.jobs(actor,project['id'])
    assert not any(j['worker_id']=='DW-A01' for j in jobs)
    review = next(j for j in jobs if j['input'].get('task_kind')=='test_case_review')
    receipt = next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['from_job_id']==review['id'])
    assert receipt['target_kind']=='person'


def test_source_change_invalidates_multihop_delivery_before_effect(team):
    store,actor,project,_,github,writer,runtime = team
    issue(github,1,'Feature discount',['feature'])
    runtime.next_sync.clear()
    runtime.tick()
    for _ in range(12):
        runtime.process_one()
        runtime.tick()
        jobs = store.jobs(actor,project['id'])
        if any(j['worker_id']=='DW-A01' and j['status']=='queued' for j in jobs):
            break
    automation = next(j for j in jobs if j['worker_id']=='DW-A01')
    runtime.process_one()
    github.values[0]['body'] += '\nChanged requirement: expected price is now 80.'
    runtime.next_sync.clear()
    runtime.tick()
    assert store.detail(actor,automation['id'])['job']['status']=='superseded'
    assert not any(w=='DW-A01' for w,v in writer.calls)


def test_pause_recipient_and_route_override_are_recoverable(team):
    store,actor,project,_,github,writer,runtime = team
    store.worker_state(actor,project['id'],'DW-L01','paused')
    issue(github,1,'Feature discount',['feature'])
    run(runtime)
    assert not any(v['number']==1 for w,v in writer.calls)
    store.worker_state(actor,project['id'],'DW-L01','active')
    run(runtime)
    assert any(w=='DW-A01' for w,v in writer.calls)


def test_team_policy_can_route_to_github_human_and_disabled_means_review(team):
    store,actor,project,_,github,writer,runtime = team
    project = store.update_project(actor,project['id'],{**project,'handoff_routes':{'DW-T01':{'kind':'github','target':'qa-owner'}}})
    issue(github,1,'Feature discount',['feature'])
    run(runtime)
    call = next(v for w,v in writer.calls if w=='DW-T01')
    assert call['target_kind']=='github' and call['target']=='qa-owner'
    receipt = next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['from_worker_id']=='DW-T01')
    assert receipt['status']=='delivered' and receipt['accepted_at'] is None
    project = store.update_project(actor,project['id'],{**project,'team_autonomy':False})
    issue(github,2,'Feature accounts',['feature'])
    run(runtime)
    job = next(j for j in store.jobs(actor,project['id']) if j['source_url'].endswith('/2'))
    assert job['status']=='awaiting_review'
    assert not any(v['number']==2 for w,v in writer.calls)


def test_human_receipt_requires_scope_and_explicit_acceptance(team):
    store,actor,project,_,github,_,runtime = team
    issue(github,1,'Feature discount',['feature'])
    run(runtime)
    receipt = next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['target_kind']=='person')
    store.add_user('other','Other',['validator'],[project['id']],'other')
    other = store.authenticate('other')
    with pytest.raises(DomainError):
        runtime.autonomy.team.receipt_action(other,receipt['id'],'accept')
    runtime.autonomy.team.receipt_action(actor,receipt['id'],'accept')
    accepted = next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['id']==receipt['id'])
    assert accepted['status']=='working' and accepted['accepted_at']
    runtime.autonomy.team.receipt_action(actor,receipt['id'],'complete','Reviewed and tested draft.')
    assert next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['id']==receipt['id'])['status']=='completed'


@pytest.mark.parametrize('change',['recipient','sender','framework'])
def test_delivered_work_resumes_current_appointment_without_republishing(team,change):
    store,actor,project,_,github,writer,runtime = team
    issue(github,1,'Feature discount',['feature'])
    runtime.next_sync.clear()
    for _ in range(12):
        runtime.tick()
        jobs=store.jobs(actor,project['id'])
        if any(j['input'].get('task_kind')=='test_case_review' for j in jobs):
            break
        runtime.process_one()
    testcase=next(j for j in jobs if j['worker_id']=='DW-T01')
    assert testcase['status']=='completed'
    if change=='framework':
        store.update_project(actor,project['id'],{**project,'framework_notes':'Cypress, TypeScript'})
    else:
        store.commission(actor,project['id'],'DW-L01' if change=='recipient' else 'DW-T01',
                         {key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    run(runtime)
    assert len([1 for w,v in writer.calls if w=='DW-T01' and v['number']==1])==1
    assert len([j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A01' and j['status']=='completed'])==1
    receipt=next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['from_job_id']==testcase['id'])
    assert receipt['status']=='completed'


def test_confirmed_recovery_checks_live_source_without_reposting(team,monkeypatch):
    store,actor,project,_,github,writer,runtime=team
    issue(github,1,'Feature discount',['feature'])
    runtime.next_sync.clear()
    runtime.tick()
    while runtime.process_one():
        pass
    finish=runtime.autonomy._finish
    monkeypatch.setattr(runtime.autonomy,'_finish',lambda *_: (_ for _ in ()).throw(RuntimeError('Local failure')))
    runtime.autonomy.deliver()
    monkeypatch.setattr(runtime.autonomy,'_finish',finish)
    github.values[0]['body']+='\nChanged before next scheduled sync.'
    with store.transaction() as db:
        db.execute('UPDATE deliveries SET next_attempt_at=NULL')
    runtime.autonomy.deliver()  # Cached observations still contain the old source.
    testcase=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T01')
    assert testcase['status']=='exception'
    assert not any(j['input'].get('task_kind')=='test_case_review' for j in store.jobs(actor,project['id']))
    assert len([1 for w,v in writer.calls if v['number']==1])==1


def test_human_approval_during_finish_recovery_has_one_automation_owner(team,monkeypatch):
    store,actor,project,_,github,_,runtime=team
    issue(github,1,'Feature discount',['feature'])
    runtime.next_sync.clear()
    runtime.tick()
    prepare=runtime.autonomy.prepare
    monkeypatch.setattr(runtime.autonomy,'prepare',lambda *_:None)
    while runtime.process_one():
        pass
    testcase=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T01')
    artifact=store.detail(actor,testcase['id'])['artifacts'][-1]
    store.review(actor,testcase['id'],artifact['id'],'approve','Human reviewed this exact testcase.',1)
    monkeypatch.setattr(runtime.autonomy,'prepare',prepare)
    run(runtime)
    automated=[j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A01' and j['source_url'].endswith('/1')]
    assert len(automated)==1


def test_parallel_bug_intake_links_existing_effect_instead_of_restarting_forever(team):
    store,actor,project,runner,github,writer,runtime=team
    issue(github,1,'Synthetic automation failure',['dw:t02','dw:a02'])
    run(runtime,60)
    jobs=[j for j in store.jobs(actor,project['id']) if j['source_url'].endswith('/1')]
    assert len(jobs)<=5
    assert len([1 for worker,payload in runner.calls if worker=='DW-T02'])<=2
    assert len([1 for worker,values in writer.calls if worker=='DW-T02'])==1
    assert all(j['status']=='completed' for j in jobs)


def test_duplicate_bug_completion_also_checks_live_source(team,monkeypatch):
    store,actor,project,runner,github,_,runtime=team
    issue(github,1,'Synthetic automation failure',['dw:t02','dw:a02'])
    runtime.next_sync.clear()
    original=runner.run
    def changed_after_analysis(worker_id,payload,**kwargs):
        result=original(worker_id,payload,**kwargs)
        if worker_id=='DW-T02' and payload.get('origin_job_id'):
            github.values[0]['body']+='\nActual source changed before linking an existing result.'
        return result
    monkeypatch.setattr(runner,'run',changed_after_analysis)
    for _ in range(15):
        runtime.tick()
        runtime.process_one()
        children=[j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02' and j['source_kind']=='handoff']
        if children and children[0]['status']=='exception':
            break
    assert children[0]['status']=='exception'
    receipt=next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['to_job_id']==children[0]['id'])
    assert receipt['status']!='completed'


def test_duplicate_result_completed_between_snapshots_is_rechecked_next_tick(team,monkeypatch):
    from contextlib import contextmanager
    store,actor,project,_,github,_,runtime=team
    issue(github,1,'Synthetic automation failure',['dw:t02','dw:a02'])
    original_prepare=runtime.autonomy.prepare
    def hold_duplicate(job_id):
        job=store.detail(actor,job_id)['job']
        if job['worker_id']=='DW-T02' and job['source_kind']=='handoff':
            return
        original_prepare(job_id)
    monkeypatch.setattr(runtime.autonomy,'prepare',hold_duplicate)
    runtime.next_sync.clear()
    for _ in range(15):
        runtime.tick()
        runtime.process_one()
        children=[j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02' and j['source_kind']=='handoff' and j['status']=='awaiting_review']
        if children:
            break
    child=children[0]
    with store.transaction() as db:
        delivery=db.execute("SELECT id FROM deliveries WHERE worker_id='DW-T02' AND state='completed'").fetchone()['id']
        db.execute("UPDATE deliveries SET state='confirmed' WHERE id=?",(delivery,))
    original_transaction=store.transaction
    count=0
    @contextmanager
    def advance_between_snapshots():
        nonlocal count
        with original_transaction() as db:
            yield db
        count+=1
        if count==1:
            with original_transaction() as db:
                db.execute("UPDATE deliveries SET state='completed' WHERE id=?",(delivery,))
    monkeypatch.setattr(store,'transaction',advance_between_snapshots)
    original_prepare(child['id'])
    monkeypatch.setattr(store,'transaction',original_transaction)
    assert store.detail(actor,child['id'])['job']['status']=='awaiting_review'
    original_prepare(child['id'])
    assert store.detail(actor,child['id'])['job']['status']=='completed'


def test_configured_cycle_is_escalated_to_person(team):
    store,actor,project,_,github,_,runtime=team
    store.update_project(actor,project['id'],{**project,'handoff_routes':{'DW-M01':{'kind':'dw','target':'DW-T01'},'DW-T01':{'kind':'dw','target':'DW-M01'}}})
    issue(github,1,'Release strategy',['dw:m01'])
    run(runtime)
    receipts=[r for r in runtime.autonomy.team.receipts(actor)['items'] if r['source_url'].endswith('/1')]
    assert len(receipts)==2 and receipts[0]['target_kind']=='person'
    assert 'vòng lặp' in receipts[0]['reason']


@pytest.mark.parametrize('human_approved',[False,True])
def test_hop_limit_routes_to_validator(team,human_approved):
    store,actor,project,_,_,_,runtime=team
    job=store.enqueue(project['id'],'DW-T01','Bounded handoff',{'body':'AC1: login works'},'manual','hop-limit','1','','pm')
    job['input']['collaboration']={'root_job_id':job['id'],'root_source':None,'root_source_key':'hop-limit',
                                  'path':['DW-T01'],'hops':8,'review_round':0}
    route=runtime.autonomy.team.choose(project,job,{'markdown':'Draft','evidence':['AC1']},'artifact-id',human_approved=human_approved)
    assert route['kind']=='person' and route['target']=='pm'
    assert 'giới hạn' in route['reason']


def test_human_approval_cannot_revisit_automation_colleague(team):
    store,actor,project,_,_,_,runtime=team
    job=store.enqueue(project['id'],'DW-T01','Review rework',{'body':'AC1: login works'},'manual','human-cycle','1','','pm')
    job['input']['collaboration']={'root_job_id':job['id'],'root_source':None,'root_source_key':'human-cycle',
                                  'path':['DW-A01','DW-L01','DW-T01'],'hops':2,'review_round':1}
    route=runtime.autonomy.team.choose(project,job,{'markdown':'Draft','evidence':['AC1']},'artifact-id',human_approved=True)
    assert route['kind']=='person' and route['target']=='pm'


def test_reappointment_with_attempted_child_is_sent_for_reconciliation(team,monkeypatch):
    store,actor,project,_,github,writer,runtime=team
    issue(github,1,'Feature discount',['feature'])
    runtime.next_sync.clear()
    for _ in range(12):
        runtime.tick()
        if any(j['input'].get('task_kind')=='test_case_review' for j in store.jobs(actor,project['id'])):
            break
        runtime.process_one()
    while runtime.process_one():
        pass
    original=runtime.autonomy._finish
    def fail_review(delivery,result):
        if delivery['worker_id']=='DW-L01' and delivery['issue_number']==1:
            raise RuntimeError('Local receiver unavailable after confirmation')
        return original(delivery,result)
    monkeypatch.setattr(runtime.autonomy,'_finish',fail_review)
    runtime.autonomy.deliver()
    monkeypatch.setattr(runtime.autonomy,'_finish',original)
    store.commission(actor,project['id'],'DW-L01',{key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    run(runtime)
    assert len([1 for w,v in writer.calls if w=='DW-L01' and v['number']==1])==1
    receipts=runtime.autonomy.team.receipts(actor)['items']
    reconciliation=next(r for r in receipts if r['id'].endswith('-reconcile'))
    assert reconciliation['target_kind']=='person' and reconciliation['status']=='received'
    assert 'đối soát' in reconciliation['reason']


def test_receipt_api_and_project_policy_validation(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    github,writer=GitHub(),Writer()
    app=create_app(data_dir=tmp_path,background=False,runner=Runner(),github=github,writer=writer)
    with TestClient(app) as client:
        assert client.get('/api/handoffs').status_code==401
        client.post('/api/login',json={'token':(tmp_path/'bootstrap-token.txt').read_text().strip()}).raise_for_status()
        project=client.post('/api/projects',json={'name':'API team','repo':'org/repo','framework_notes':'Playwright','automation':{'enabled':False}}).json()
        assert project['team_autonomy'] is True and project['handoff_routes']=={}
        invalid=client.patch('/api/projects/'+project['id'],json={**{k:project[k] for k in ('name','repo','framework_notes')},'handoff_routes':{'DW-T01':{'kind':'dw','target':'DW-T01'}}})
        assert invalid.status_code==422
        for worker_id in ('DW-T01','DW-L01','DW-A01'):
            client.post(f"/api/projects/{project['id']}/workers/{worker_id}/commission",json={key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}).raise_for_status()
        app.state.runtime.tick()
        issue(github,1,'Feature discount',['feature'])
        run(app.state.runtime)
        handoffs=client.get('/api/handoffs',params={'project_id':project['id']}).json()
        receipt=next(r for r in handoffs['items'] if r['target_kind']=='person')
        assert receipt['status']=='received'
        detail=client.get('/api/jobs/'+receipt['from_job_id']).json()
        assert any(r['id']==receipt['id'] for r in detail['handoffs'])
        client.post('/api/handoffs/'+receipt['id']+'/accept').raise_for_status()
        assert client.post('/api/handoffs/'+receipt['id']+'/complete',json={'note':''}).status_code==422
        client.post('/api/handoffs/'+receipt['id']+'/complete',json={'note':'Human verification recorded.'}).raise_for_status()
        assert next(r for r in client.get('/api/handoffs').json()['items'] if r['id']==receipt['id'])['status']=='completed'
