import json
from contextlib import contextmanager

import pytest
from app.store import Store,DomainError
from app.runtime import Runtime


class Offline:
    def issues(self,repo): return []


@pytest.fixture
def office(tmp_path):
    store=Store(tmp_path/'state.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'token')
    actor=store.authenticate('token')
    project=store.create_project(actor,{'name':'Headless','repo':'org/repo','auto_sync':True,'automation':{'enabled':False}})
    for worker in ('DW-T01','DW-L01','DW-P01'):
        store.commission(actor,project['id'],worker,{key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    runtime=Runtime(store,github=Offline())
    return store,actor,project,runtime


def job(store,project):
    return store.enqueue(project['id'],'DW-T01','Design TC',{'body':'AC-1'},'manual','case1','v1','','pm')


def test_handoff_completion_does_not_close_root_problem(office):
    store,actor,project,runtime=office
    root=job(store,project)
    runtime.cases.reconcile()
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
    runtime.cases.reconcile()
    case=runtime.cases.list(actor)[0]
    assert case['state']=='awaiting_verification'
    assert case['root_job_id']==root['id']
    assert runtime.cases.detail(actor,case['id'])['steps'][0]['job_id']==root['id']


def test_verification_requires_authorized_person_and_evidence(office):
    store,actor,project,runtime=office
    root=job(store,project)
    runtime.cases.reconcile()
    case=runtime.cases.list(actor)[0]
    with pytest.raises(DomainError): runtime.cases.verify(actor,case['id'],'Checked',['TC-1'])
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
    runtime.cases.reconcile()
    with pytest.raises(DomainError): runtime.cases.verify(actor,case['id'],'Checked',[])
    runtime.cases.verify(actor,case['id'],'Đã đối chiếu AC-1',['TC-1 reviewed'])
    assert runtime.cases.detail(actor,case['id'])['case']['state']=='verified'
    runtime.cases.reconcile()
    assert runtime.cases.list(actor)[0]['state']=='verified'
    runtime.cases.reopen(actor,case['id'],'AC thay đổi')
    assert runtime.cases.list(actor)[0]['state']!='verified'


def test_scope_and_email_admin_rules(office):
    store,actor,project,runtime=office
    job(store,project); runtime.cases.reconcile()
    case=runtime.cases.list(actor)[0]
    other={'id':'other','roles':['validator'],'projects':['other']}
    with pytest.raises(DomainError): runtime.cases.detail(other,case['id'])
    with pytest.raises(DomainError): store.set_email(other,'pm','other@example.test')
    store.set_email(actor,'pm','pm@example.test')
    with store.transaction() as db:
        assert db.execute("SELECT email FROM users WHERE id='pm'").fetchone()[0]=='pm@example.test'


def test_p01_receives_status_but_report_does_not_create_recursive_cases(office):
    store,actor,project,runtime=office
    job(store,project); runtime.cases.reconcile()
    workers={w['id']:w for w in store.workers(actor,project['id'])}
    runtime.autonomy.duties(project,workers)
    reports=[j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-P01']
    assert len(reports)==1
    assert reports[0]['input']['work_status']['total']==1
    runtime.cases.reconcile()
    assert len(runtime.cases.list(actor))==1


def test_existing_project_gains_uncommissioned_p01(tmp_path):
    store=Store(tmp_path/'state.sqlite3')
    store.add_user('pm','PM',['owner'],['*'],'token')
    actor=store.authenticate('token')
    project=store.create_project(actor,{'name':'Existing'})
    with store.transaction() as db: db.execute("DELETE FROM workers WHERE id='DW-P01'")
    reopened=Store(store.path)
    assert next(w for w in reopened.workers(actor,project['id']) if w['id']=='DW-P01')['state']=='draft'


def test_changed_issue_and_current_parallel_roles_share_case_history(office):
    store,actor,project,runtime=office
    def issue(worker,body):
        return store.enqueue(project['id'],worker,'Story',{'title':'Story','body':body,'labels':[]},
                             'github','org/repo#42',body,'https://github.com/org/repo/issues/42','monitor')
    original=issue('DW-T01','Missing AC')
    runtime.cases.reconcile()
    case_id=runtime.cases.list(actor)[0]['id']
    child=store.enqueue(project['id'],'DW-L01','Old followup',{'origin_job_id':original['id']},
                        'handoff','old','1','','runtime')
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='exception' WHERE id=?",(child['id'],))
    second=issue('DW-T01','AC supplied')
    third=issue('DW-L01','AC supplied')
    runtime.cases.reconcile()
    assert [(c['id'],c['state']) for c in runtime.cases.list(actor)]==[(case_id,'working')]
    detail=runtime.cases.detail(actor,case_id)
    assert {s['job_id'] for s in detail['steps']}=={s['id'] for s in (original,child,second,third)}
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(second['id'],))
        db.execute("UPDATE jobs SET status='needs_input' WHERE id=?",(third['id'],))
    runtime.cases.reconcile()
    assert runtime.cases.list(actor)[0]['current_job_id']==third['id']


def test_ci_rerun_preserves_case_and_excludes_previous_attempt(office):
    store,actor,project,runtime=office
    for attempt in (1,2):
        run=store.enqueue(project['id'],'DW-L01','CI run',{'ci_source':{'id':88,'attempt':attempt}},
                          'github_actions',f'org/repo:actions:88:{attempt}',str(attempt),'','scheduler')
        if attempt==1:
            with store.transaction() as db:
                db.execute("UPDATE jobs SET status='exception' WHERE id=?",(run['id'],))
        runtime.cases.reconcile()
    cases=runtime.cases.list(actor)
    assert len(cases)==1 and cases[0]['state']=='working'
    assert len(runtime.cases.detail(actor,cases[0]['id'])['steps'])==2


def test_blocked_child_delivery_identifies_recipient_and_evidence(office):
    store,actor,project,runtime=office
    root=job(store,project)
    store.add_user('lead','Lead',['validator'],[project['id']],'lead-token')
    child=store.enqueue(project['id'],'DW-L01','Review',{'origin_job_id':root['id']},
                        'handoff','review','1','','pm')
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
        db.execute("UPDATE jobs SET status='awaiting_delivery',validator='lead' WHERE id=?",(child['id'],))
        db.execute("UPDATE workers SET state='paused' WHERE project_id=? AND id='DW-P01'",(project['id'],))
        db.execute("""INSERT INTO deliveries(id,job_id,artifact_id,project_id,project_version,repo,issue_number,target_kind,
                   target,report,expected_source,last_error,created_at,updated_at)
                   VALUES('op',?,'art',?,1,'org/repo',0,'dw','DW-P01','','{}','DW-P01 paused','2026','2026')""",
                   (child['id'],project['id']))
    runtime.cases.reconcile()
    report=runtime.cases.summary(project['id'])['cases'][0]
    assert (report['state'],report['assignee'],report['current_job_id'])==('blocked','lead',child['id'])
    assert 'DW-P01' in report['blocker']
    with store.transaction() as db:
        event=db.execute("SELECT * FROM audit WHERE action='case_attention'").fetchone()
    assert event['job_id']==child['id']
    detail=json.loads(event['detail'])
    assert (detail['recipient'],detail['state'],detail['revision'])==('lead','blocked',report['revision'])


def test_reopen_requires_current_responsibility_and_a_verified_case(office):
    store,actor,project,runtime=office
    root=job(store,project)
    runtime.cases.reconcile()
    case_id=runtime.cases.list(actor)[0]['id']
    with pytest.raises(DomainError) as error: runtime.cases.reopen(actor,case_id,'Correction')
    assert error.value.status==409
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
    runtime.cases.verify(actor,case_id,'Checked',['AC-1'])
    outsider={'id':'different','roles':['validator'],'projects':[project['id']]}
    with pytest.raises(DomainError) as error: runtime.cases.reopen(outsider,case_id,'Correction')
    assert error.value.status==403
    assert runtime.cases.detail(actor,case_id)['case']['state']=='verified'


def test_verification_reads_work_and_receipts_under_the_same_write_lock(office,monkeypatch):
    store,actor,project,runtime=office
    root=job(store,project)
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
    runtime.cases.reconcile()
    case_id=runtime.cases.list(actor)[0]['id']
    transactions=[]
    transaction=store.transaction
    @contextmanager
    def observe():
        with transaction() as db:
            statements=[]
            db.set_trace_callback(statements.append)
            transactions.append(statements)
            yield db
    monkeypatch.setattr(store,'transaction',observe)
    runtime.cases.verify(actor,case_id,'Checked',['run-1'])
    write=next(statements for statements in transactions if any("case_verified" in q and "INSERT INTO audit" in q for q in statements))
    assert any('FROM jobs' in q for q in write)
    assert any('FROM handoffs' in q for q in write)


def test_cross_project_provenance_never_exposes_foreign_step(office):
    store,actor,project,runtime=office
    root=job(store,project)
    other=store.create_project(actor,{'name':'Other'})
    store.commission(actor,other['id'],'DW-L01',{k:'pm' for k in ('work_assigner','business_owner','validator','backup_validator','technical_owner')})
    store.enqueue(other['id'],'DW-L01','Other task',{'origin_job_id':root['id']},'handoff','bad','1','','pm')
    runtime.cases.reconcile()
    case=runtime.cases.list(actor,project['id'])[0]
    assert [s['job_id'] for s in runtime.cases.detail(actor,case['id'])['steps']]==[root['id']]


def test_old_repo_binding_cannot_be_verified_after_away_and_back(office):
    store,actor,project,runtime=office
    def issue(version):
        return store.enqueue(project['id'],'DW-T01','Story',{'body':'AC-1'},'github','org/repo#9',version,'','pm')
    original=issue('one')
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(original['id'],))
    runtime.cases.reconcile()
    old=runtime.cases.list(actor)[0]['id']
    for repo in ('org/other','org/repo'):
        data=store.project(project['id'])
        store.update_project(actor,project['id'],{**data,'repo':repo})
    new=issue('two')
    runtime.cases.reconcile()
    assert len(runtime.cases.list(actor))==2
    assert runtime.cases.detail(actor,old)['case']['state']=='superseded'
    assert runtime.cases.list(actor)[-1]['current_job_id']==new['id']
    with pytest.raises(DomainError): runtime.cases.verify(actor,old,'Old receipt',['reference'])


def test_missing_facts_and_verified_evidence_flow_to_report(office):
    store,actor,project,runtime=office
    root=job(store,project)
    claim=store.claim()
    store.finish(root['id'],claim['claim_token'],{'summary':'Draft','markdown':'draft',
                'missing_information':['Expected rounding rule for AC-1'],'evidence':['TC-4']})
    runtime.cases.reconcile()
    report=runtime.cases.summary(project['id'])['cases'][0]
    assert 'Expected rounding rule for AC-1' in report['blocker']
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(root['id'],))
    runtime.cases.verify(actor,report['id'],'AC-1 checked',['run-22'])
    verified=runtime.cases.summary(project['id'])['cases'][0]
    assert verified['latest_feedback']['note']=='AC-1 checked'
    assert verified['latest_feedback']['evidence']==['run-22']
    runtime.cases.reopen(actor,report['id'],'New rounding evidence')
    reopened=runtime.cases.summary(project['id'])['cases'][0]
    assert 'New rounding evidence' in reopened['latest_feedback']['note']


def test_legacy_duplicate_case_ids_redirect_and_attestations_survive(office):
    from app.work_cases import WorkCases

    store,actor,project,runtime=office
    roots=[store.enqueue(project['id'],worker,'Story',{'body':'AC'},'github','org/repo#1',worker,'','pm')
           for worker in ('DW-T01','DW-L01')]
    evidence=json.dumps({'actor':'pm','note':'Older verification','evidence':['run-1']})
    with store.transaction() as db:
        # Recreate the schema that shipped before case identity/assignment columns.
        db.execute('DROP TABLE work_cases')
        db.execute("""CREATE TABLE work_cases(id TEXT PRIMARY KEY,project_id TEXT,root_job_id TEXT UNIQUE,title TEXT,
                   owner TEXT,state TEXT,revision INTEGER DEFAULT 1,snapshot TEXT DEFAULT '',verification TEXT,
                   created_at TEXT,updated_at TEXT)""")
        for n,root in enumerate(roots):
            db.execute("INSERT INTO work_cases VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (str(n),project['id'],root['id'],'Story','pm','verified',3,'old',evidence,str(n),str(n)))
            db.execute('INSERT INTO case_steps VALUES(?,?)',(str(n),root['id']))
    cases=WorkCases(store)
    cases.reconcile()
    assert [c['id'] for c in cases.list(actor)]==['0']
    assert {s['job_id'] for s in cases.detail(actor,'1')['steps']}=={r['id'] for r in roots}
    with store.transaction() as db:
        assert db.execute("SELECT verification FROM work_cases WHERE id='1'").fetchone()[0]==evidence
    assert len(cases.detail(actor,'0')['attestations'])==2
