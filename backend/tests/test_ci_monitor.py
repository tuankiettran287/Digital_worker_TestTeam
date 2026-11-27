import copy
import json

import pytest

from app.runtime import Runtime
from app.store import Store, DomainError
from app.teamwork import Teamwork


def run_data(**changes):
    return {**dict(repo='org/repo', id=101, attempt=1, workflow_id=7, name='Tests', event='push',
                branch='main', head_repo='org/repo', head_sha='a'*40, status='completed',
                conclusion='failure', url='https://github.com/org/repo/actions/runs/101',
                created_at='2026-11-25T10:00:00Z', updated_at='2026-11-25T10:01:00Z'), **changes}


class Actions:
    def __init__(self):
        self.values = [run_data()]
        self.current = {101: self.values[0]}
        self.snapshots = []
        self.on_snapshot = None

    def runs(self, repo, since, **kwargs):
        return copy.deepcopy(self.values)

    def run(self, repo, number, **kwargs):
        return copy.deepcopy(self.current[number])

    def snapshot(self, repo, number, attempt, **kwargs):
        self.snapshots.append((number, attempt))
        if self.on_snapshot:
            self.on_snapshot()
        return {**self.run(repo, number), 'jobs_total':1, 'logs_omitted':0, 'jobs':[
            {'id':201, 'run_id':number, 'attempt':attempt, 'head_sha':'a'*40, 'name':'pytest',
             'status':'completed', 'conclusion':'failure',
             'url':f'https://github.com/{repo}/actions/runs/{number}/job/201',
             'steps':[{'number':2,'name':'Run tests','status':'completed','conclusion':'failure'}],
             'log':{'status':'available','text':'NoSuchElement: #old-login','error':''}}]}


class GitHub:
    def issues(self, repo):
        return []


class Runner:
    def __init__(self, outcome='automation_issue'):
        self.outcome = outcome
        self.payloads = []

    def run(self, worker, payload, **kwargs):
        self.payloads.append(payload)
        return {'summary':'Phân loại lỗi', 'markdown':'Locator #old-login cần đối chiếu DOM hiện hành.',
                'missing_information':[], 'evidence':[payload['ci_source']['url']],
                'team_decision':{'outcome':self.outcome,'reason':'Log chỉ rõ locator; có bước xác minh DOM.'}}


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path/'office.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'secret')
    actor = store.authenticate('secret')
    project = store.create_project(actor, {'name':'CI pilot','repo':'org/repo','github_mode':'read_write','auto_sync':True,
                                         'framework_notes':'pytest'})
    with store.transaction() as db:
        db.execute("UPDATE projects SET autonomy_started_at='2026-11-25T09:00:00Z' WHERE id=?",(project['id'],))
    for worker in ('DW-A02','DW-A01','DW-T02','DW-L01'):
        store.commission(actor,project['id'],worker,{key:'pm' for key in
                         ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    project = store.project(project['id'])
    actions = Actions()
    runner = Runner()
    runtime = Runtime(store,github=GitHub(),runner=runner,actions=actions)
    return store,actor,project,actions,runner,runtime


def ci_jobs(store, actor, project):
    return [j for j in store.jobs(actor,project['id']) if j['source_kind']=='github_actions']


def test_poll_receives_once_and_preserves_evidence_on_restart(setup):
    store,actor,project,actions,runner,runtime = setup
    runtime.ci.poll_project(project)
    jobs = ci_jobs(store,actor,project)
    assert len(jobs)==1
    assert jobs[0]['worker_id']=='DW-A02'
    assert jobs[0]['input']['ci_evidence']['jobs'][0]['log']['text'].startswith('NoSuchElement')
    assert jobs[0]['input']['ci_source']['attempt']==1
    runtime.ci.poll_project(project)
    other = Runtime(store,github=GitHub(),actions=actions)
    other.ci.poll_project(project)
    assert len(ci_jobs(store,actor,project))==1
    assert len(actions.snapshots)==1
    assert other.ci.detail(actor,project['id'])['watch']['last_checked']


def test_a02_automatically_hands_automation_failure_to_a01(setup):
    store,actor,project,actions,runner,runtime = setup
    runtime.ci.poll_project(project)
    assert runtime.process_one()
    runtime.autonomy.deliver()
    jobs = store.jobs(actor,project['id'])
    a01 = next(j for j in jobs if j['worker_id']=='DW-A01')
    assert a01['input']['automation_maintenance']
    assert a01['input']['ci_source']['id']==101
    assert a01['input']['ci_evidence']['jobs'][0]['id']==201
    assert Teamwork.provenance(a01)['root_ci']['attempt']==1
    current=store.project(project['id'])
    with store.transaction() as db:
        assert Teamwork.valid(db,current,a01)


@pytest.mark.parametrize('outcome,target',[('product_bug','DW-T02'),('infrastructure','pm'),('unknown','pm')])
def test_ci_classification_routes_to_colleague_or_person(setup,outcome,target):
    store,actor,project,actions,runner,runtime = setup
    runner.outcome=outcome
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    with store.transaction() as db:
        receipt=db.execute('SELECT * FROM handoffs').fetchone()
        assert receipt['target']==target


def test_fork_failure_does_not_authorize_main_repo_repair(setup):
    store,actor,project,actions,runner,runtime = setup
    actions.values[0]['head_repo']='outsider/repo'
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert not any(j['worker_id']=='DW-A01' for j in store.jobs(actor,project['id']))
    with store.transaction() as db:
        assert db.execute('SELECT target FROM handoffs').fetchone()['target']=='pm'


def test_attempt_change_revokes_pending_chain_and_queues_new_analysis(setup):
    store,actor,project,actions,runner,runtime = setup
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    prior=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A01')
    actions.values[0]['attempt']=2
    runtime.ci.poll_project(project)
    runtime.autonomy.invalidate_handoffs(project)
    assert store.detail(actor,prior['id'])['job']['status']=='superseded'
    assert len(ci_jobs(store,actor,project))==2


def test_in_progress_run_survives_cursor_advancing(setup):
    store,actor,project,actions,runner,runtime = setup
    actions.values[0].update(status='in_progress',conclusion=None)
    runtime.ci.poll_project(project)
    second={**run_data(),'id':102,'url':'https://github.com/org/repo/actions/runs/102',
            'created_at':'2026-11-25T11:00:00Z','status':'completed','conclusion':'success'}
    actions.values=[second]
    actions.current[102]=second
    runtime.ci.poll_project(project)
    actions.current[101].update(status='completed',conclusion='failure')
    runtime.ci.poll_project(project)
    assert len(ci_jobs(store,actor,project))==1
    assert ci_jobs(store,actor,project)[0]['input']['ci_source']['id']==101


def test_snapshot_failure_stays_pending_for_retry(setup):
    store,actor,project,actions,runner,runtime = setup
    def broken():
        raise RuntimeError('logs temporarily unavailable password=example-secret')
    actions.on_snapshot=broken
    runtime.ci.poll_project(project)
    assert ci_jobs(store,actor,project)==[]
    watch=runtime.ci.detail(actor,project['id'])['watch']
    assert watch['pending_count']==1
    assert 'example-secret' not in json.dumps(watch)
    actions.on_snapshot=None
    runtime.ci.poll_project(project)
    assert len(ci_jobs(store,actor,project))==1


@pytest.mark.parametrize('change',['pause','rebind','worker','workflows'])
def test_binding_changes_during_read_cannot_enqueue(setup,change):
    store,actor,project,actions,runner,runtime = setup
    def changed():
        if change=='worker':
            store.worker_state(actor,project['id'],'DW-A02','paused')
        else:
            values={**project}
            if change=='pause': values['auto_sync']=False
            if change=='rebind': values['repo']='org/other'
            if change=='workflows': values['actions']={'enabled':True,'workflow_ids':[99]}
            store.update_project(actor,project['id'],values)
    actions.on_snapshot=changed
    runtime.ci.poll_project(project)
    assert not ci_jobs(store,actor,project)


def test_no_historical_or_success_run_and_workflow_filter(setup):
    store,actor,project,actions,runner,runtime = setup
    actions.values[0]['created_at']='2026-11-24T01:00:00Z'
    runtime.ci.poll_project(project)
    assert not ci_jobs(store,actor,project)
    actions.values=[run_data()]
    actions.values[0]['conclusion']='success'
    runtime.ci.poll_project(project)
    assert not ci_jobs(store,actor,project)


def test_disabled_actions_holds_queued_work(setup):
    store,actor,project,actions,runner,runtime = setup
    runtime.ci.poll_project(project)
    values={**project,'actions':{'enabled':False,'workflow_ids':[]}}
    store.update_project(actor,project['id'],values)
    assert store.claim() is None
    runtime.ci.poll_project(store.project(project['id']))
    assert runtime.ci.detail(actor,project['id'])['watch']['status']=='paused'
    store.update_project(actor,project['id'],{**values,'actions':{'enabled':True,'workflow_ids':[]}})
    assert store.claim()['worker_id']=='DW-A02'


def test_detail_respects_project_scope(setup):
    store,actor,project,actions,runner,runtime = setup
    with pytest.raises(DomainError) as error:
        runtime.ci.detail({'id':'other','roles':[],'projects':[]},project['id'])
    assert error.value.status==403


class CIIssues:
    def __init__(self):
        self.calls=[]
        self.created=0
        self.fail_once=False
        self.issue=None

    def publish_bug(self, **args):
        self.calls.append(args['creation_state'])
        if not args['creation_state']:
            args['record_intent']('posting')
            args['before_write']()
            self.created+=1
            self.issue={'number':70,'title':args['title'],'body':'CI original source',
                        'url':'https://github.com/org/repo/issues/70','labels':[],
                        'updated_at':'2026-11-25T11:00:00Z'}
        if self.fail_once:
            self.fail_once=False
            raise RuntimeError('Response lost; reconcile next tick.')
        return {'number':70,'url':self.issue['url'],'body_applied':True,'assignee':args['target'],
                'operation_id':args['operation_id'],'issue_source':self.issue}


def test_ci_bug_publication_preserves_intent_and_hands_real_issue_to_l01(setup):
    store,actor,project,actions,runner,runtime=setup
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runtime.github.issue=lambda repo,number:publisher.issue
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    runtime.process_one()  # T02 normalizes before publication.
    publisher.fail_once=True
    runtime.autonomy.deliver()
    with store.transaction() as db:
        delivery=dict(db.execute("SELECT * FROM deliveries WHERE effect_kind='ci_bug'").fetchone())
        assert delivery['creation_state']=='posting'
        assert delivery['state']=='queued'
        db.execute('UPDATE deliveries SET next_attempt_at=NULL WHERE id=?',(delivery['id'],))
    runtime.autonomy.deliver()
    assert publisher.created==1
    assert publisher.calls==['','posting']
    l01=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-L01')
    assert Teamwork.source(l01)['number']==70
    assert l01['input']['ci_source']['id']==101
    assert l01['source_url']=='https://github.com/org/repo/issues/70'


def test_live_ci_guard_stops_publication_when_rerun_succeeds(setup):
    store,actor,project,actions,runner,runtime=setup
    runtime.ci.poll_project(project)
    runtime.process_one()
    actions.current[101].update(attempt=2,conclusion='success')
    runtime.autonomy.deliver()
    assert not any(j['worker_id']=='DW-A01' for j in store.jobs(actor,project['id']))
    with store.transaction() as db:
        assert db.execute('SELECT state FROM deliveries').fetchone()[0]=='requires_attention'


def test_success_observation_revokes_unstarted_analysis(setup):
    store,actor,project,actions,runner,runtime=setup
    runtime.ci.poll_project(project)
    old=ci_jobs(store,actor,project)[0]
    actions.current[101]['conclusion']='success'
    runtime.ci.poll_project(project)
    assert store.detail(actor,old['id'])['job']['status']=='superseded'
    assert not runtime.process_one()


def test_excluded_workflow_neither_queues_nor_blocks_in_scope_work(setup):
    store,actor,project,actions,runner,runtime=setup
    project=store.update_project(actor,project['id'],{**project,'actions':{'enabled':True,'workflow_ids':[8]}})
    actions.values.append(run_data(id=102,workflow_id=8,url='https://github.com/org/repo/actions/runs/102'))
    actions.current[102]=actions.values[1]
    runtime.ci.poll_project(project)
    assert [j['input']['ci_source']['workflow_id'] for j in ci_jobs(store,actor,project)]==[8]
    assert runtime.ci.detail(actor,project['id'])['watch']['pending_count']==0


def test_new_analysis_keeps_previous_attempt_in_comparison_evidence(setup):
    store,actor,project,actions,runner,runtime=setup
    actions.current[101]['conclusion']='success'
    runtime.ci.poll_project(project)
    actions.current[101].update(attempt=2,conclusion='failure')
    runtime.ci.poll_project(project)
    job=ci_jobs(store,actor,project)[0]
    history=job['input']['ci_evidence']['related_runs']
    assert any(r['attempt']==1 and r['conclusion']=='success' for r in history)


def test_flaky_without_comparison_is_sent_to_validator(setup):
    store,actor,project,actions,runner,runtime=setup
    runner.outcome='flaky'
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert not any(j['worker_id']=='DW-A01' for j in store.jobs(actor,project['id']))


def test_t02_ci_issue_disabled_does_not_publish(setup):
    store,actor,project,actions,runner,runtime=setup
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one()
    runtime.autonomy.deliver()
    runtime.process_one()
    store.update_project(actor,project['id'],{**project,'actions':{'enabled':False,'workflow_ids':[]}})
    runtime.autonomy.deliver()
    assert publisher.created==0


def test_ci_bug_honors_configured_github_assignee(setup):
    store,actor,project,actions,runner,runtime=setup
    project=store.update_project(actor,project['id'],{**project,'bug_handoff_kind':'github','bug_handoff_target':'developer'})
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one(); runtime.autonomy.deliver(); runtime.process_one(); runtime.autonomy.deliver()
    with store.transaction() as db:
        row=db.execute("SELECT * FROM deliveries WHERE effect_kind='ci_bug'").fetchone()
        assert row['target_kind']=='github' and row['target']=='developer'
        assert row['issue_number']==70


def test_ambiguous_creation_retry_resumes_same_operation(setup):
    store,actor,project,actions,runner,runtime=setup
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one(); runtime.autonomy.deliver(); runtime.process_one()
    publisher.fail_once=True
    runtime.autonomy.deliver()
    t02=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-T02')
    with store.transaction() as db:
        row=db.execute("SELECT * FROM deliveries WHERE effect_kind='ci_bug'").fetchone()
        operation=row['id']
        db.execute("UPDATE deliveries SET state='failed',attempts=3 WHERE id=?",(operation,))
        db.execute("UPDATE jobs SET status='exception' WHERE id=?",(t02['id'],))
    with pytest.raises(DomainError):
        store.retry(actor,t02['id'],'Reconcile existing creation')
    assert runtime.autonomy.resume_confirmed(actor,t02['id'],'Reconcile existing creation')
    runtime.autonomy.deliver()
    with store.transaction() as db:
        rows=db.execute("SELECT id,state FROM deliveries WHERE effect_kind='ci_bug'").fetchall()
        assert [(r['id'],r['state']) for r in rows]==[(operation,'completed')]
    assert publisher.created==1


def test_created_ci_issue_does_not_reenter_bug_inbox(setup):
    store,actor,project,actions,runner,runtime=setup
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runtime.github.issue=lambda repo,number:publisher.issue
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one(); runtime.autonomy.deliver(); runtime.process_one(); runtime.autonomy.deliver()
    issue=dict(publisher.issue)
    runtime.github.issues=lambda repo:[issue]
    assert runtime.sync(project['id'],actor)['created']==0


def test_pending_previous_assignment_is_not_reimported_after_rebind(setup):
    store,actor,project,actions,runner,runtime=setup
    actions.on_snapshot=lambda:(_ for _ in ()).throw(RuntimeError('temporary failure'))
    runtime.ci.poll_project(project)
    other=store.update_project(actor,project['id'],{**project,'repo':'org/other'})
    current=store.update_project(actor,project['id'],{**other,'repo':'org/repo'})
    with store.transaction() as db:
        db.execute("UPDATE projects SET autonomy_started_at='2026-11-25T11:00:00Z' WHERE id=?",(project['id'],))
    actions.on_snapshot=None
    actions.values=[]
    runtime.ci.poll_project(store.project(project['id']))
    assert not ci_jobs(store,actor,project)


@pytest.mark.parametrize('event',['pull_request_target','pull_request','workflow_run'])
def test_indirect_or_pr_source_requires_validator(setup,event):
    store,actor,project,actions,runner,runtime=setup
    actions.current[101]['event']=event
    runtime.ci.poll_project(project)
    runtime.process_one(); runtime.autonomy.deliver()
    assert not any(j['worker_id']=='DW-A01' for j in store.jobs(actor,project['id']))


def test_pause_during_delivery_read_resumes_without_conflict(setup):
    store,actor,project,actions,runner,runtime=setup
    runtime.ci.poll_project(project)
    runtime.process_one()
    original=actions.run
    def paused(*args,**kwargs):
        store.update_project(actor,project['id'],{**project,'actions':{'enabled':False,'workflow_ids':[]}})
        return original(*args,**kwargs)
    actions.run=paused
    runtime.autonomy.deliver()
    with store.transaction() as db:
        assert db.execute('SELECT state FROM deliveries').fetchone()[0] in ('queued','applying')
    actions.run=original
    store.update_project(actor,project['id'],{**project,'actions':{'enabled':True,'workflow_ids':[]}})
    runtime.autonomy.deliver()
    assert any(j['worker_id']=='DW-A01' for j in store.jobs(actor,project['id']))


def test_snapshot_errors_do_not_starve_sixth_pending_run(setup):
    store,actor,project,actions,runner,runtime=setup
    actions.values=[run_data(id=n,url=f'https://github.com/org/repo/actions/runs/{n}') for n in range(101,107)]
    actions.current={r['id']:r for r in actions.values}
    original=actions.snapshot
    def selective(repo,number,attempt,**kwargs):
        if number<106: raise RuntimeError('temporary logs failure')
        return original(repo,number,attempt,**kwargs)
    actions.snapshot=selective
    runtime.ci.poll_project(project)
    runtime.ci.poll_project(project)
    assert any(j['input']['ci_source']['id']==106 for j in ci_jobs(store,actor,project))


def test_persisted_pending_drains_even_if_discovery_fails(setup):
    store,actor,project,actions,runner,runtime=setup
    actions.on_snapshot=lambda:(_ for _ in ()).throw(RuntimeError('temporary logs failure'))
    runtime.ci.poll_project(project)
    actions.on_snapshot=None
    actions.runs=lambda *a,**kw:(_ for _ in ()).throw(RuntimeError('listing unavailable'))
    runtime.ci.poll_project(project)
    assert len(ci_jobs(store,actor,project))==1


def test_completed_issue_marker_does_not_hide_human_edit_or_other_issue(setup):
    store,actor,project,actions,runner,runtime=setup
    publisher=CIIssues()
    runtime.autonomy.ci_writer=publisher
    runner.outcome='product_bug'
    runtime.ci.poll_project(project)
    runtime.process_one(); runtime.autonomy.deliver(); runtime.process_one(); runtime.autonomy.deliver()
    with store.transaction() as db:
        operation=db.execute("SELECT id FROM deliveries WHERE effect_kind='ci_bug'").fetchone()[0]
    marked={**publisher.issue,'body':f'<!-- digital-worker:ci-issue:v1:{operation} -->\nUpdated human requirement',
            'labels':['dw:t01']}
    assert not runtime.autonomy.owns_ci_issue(project,marked)
    assert not runtime.autonomy.owns_ci_issue(project,{**marked,'number':99})


def test_bounded_discovery_cursor_advances_only_with_durable_metadata(setup):
    store,actor,project,actions,runner,runtime=setup
    class Batch(list):
        scanned_until='2026-11-25T12:00:00Z'
    actions.runs=lambda *a,**kw:Batch([])
    runtime.ci.poll_project(project)
    assert runtime.ci.detail(actor,project['id'])['watch']['since']=='2026-11-25T12:00:00Z'
