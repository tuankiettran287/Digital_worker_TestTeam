"""A02 feedback resumes an existing automation operation, never a replacement PR."""
import json

from app.runtime import Runtime
from test_automation_execution import execution


class Offline:
    def issues(self, repo):
        return []


class Analyst:
    def run(self, worker_id, payload, **kwargs):
        assert worker_id == 'DW-A02'
        return {'summary':'Assertion belongs to the automation implementation',
                'markdown':'Fix generated assertion to match approved TC-1; the recorded check failed.',
                'missing_information':[],
                'evidence':[payload['automation_execution']['pr_url'],
                            payload['automation_execution']['checks'][-1]['log_url']],
                'team_decision':{'outcome':'automation_issue','reason':'The actual failing assertion conflicts with the approved expected value.'}}


def failed_team(execution):
    store, actor, project, job, repository, coder, executor = execution
    store.commission(actor, project['id'], 'DW-A02', {key:'pm' for key in
        ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    payload = {**job['input'], 'autonomy':{'team_workflow':True, 'background_only':True,
                                         'project_version':project['version']}}
    with store.transaction() as db:
        db.execute('UPDATE jobs SET input=? WHERE id=?', (json.dumps(payload), job['id']))
    store.release(job['id'], job['claim_token'])
    coder.repair = False
    runtime = Runtime(store, runner=Analyst(), github=Offline(), automation=executor)
    assert runtime.process_one()
    runtime.autonomy.deliver()
    analyst = next(entry for entry in store.jobs(actor, project['id']) if entry['worker_id']=='DW-A02')
    return store, actor, project, job, repository, coder, executor, runtime, analyst


def test_a02_analysis_resumes_original_a01_and_updates_same_pr(execution):
    store, actor, project, original, repo, coder, executor, runtime, analyst = failed_team(execution)
    initial = executor._load(original['id'])
    assert initial['test_status']=='failed' and len(repo.prs)==1
    assert runtime.process_one()
    runtime.autonomy.deliver()
    current = store.detail(actor, original['id'])['job']
    assert current['status']=='queued'
    runtime.cases.reconcile()
    assert runtime.cases.list(actor, project['id'])[0]['state']=='working'
    assert len([entry for entry in store.jobs(actor, project['id']) if entry['worker_id']=='DW-A01'])==1
    coder.repair = True
    assert runtime.process_one()
    runtime.autonomy.deliver()
    repaired = executor._load(original['id'])
    assert repaired['test_status']=='passed'
    assert repaired['pr_number']==initial['pr_number']
    assert repaired['branch']==initial['branch']
    assert repaired['revision_round']==1
    assert len(repo.prs)==1 and len(repo.revisions)==1
    assert 'actual failing assertion' in coder.calls[-1]['feedback']
    before = len(coder.calls)
    runtime.autonomy.deliver(); runtime.autonomy.prepare_waiting()
    assert not runtime.process_one()
    assert len(coder.calls)==before


def test_exhausted_analysis_budget_does_not_queue_a_third_analysis(execution):
    store, actor, project, job, repo, coder, executor = execution
    runtime = Runtime(store, runner=Analyst(), github=Offline(), automation=executor)
    job['input']['automation_analysis_round']=2
    result={'execution':{'phase':'published','test_status':'failed','pr_url':'https://github.com/org/repo/pull/17'},
            'evidence':['actual-check.log']}
    route=runtime.autonomy.team.choose(project,job,result,'artifact')
    assert route['kind']=='person' and route['target']=='pm'
    assert '2' in route['reason'] and result['execution']['pr_url'] in route['reason']


def test_analysis_checkpoint_must_belong_to_same_repository(execution):
    store, actor, project, original, repo, coder, executor, runtime, analyst = failed_team(execution)
    with store.transaction() as db:
        payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(analyst['id'],)).fetchone()[0])
        payload['automation_execution']['repo']='other/repo'
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(payload),analyst['id']))
    assert runtime.process_one()
    runtime.autonomy.deliver()
    assert store.detail(actor,original['id'])['job']['status']=='completed'
    with store.transaction() as db:
        assert not db.execute("SELECT 1 FROM automation_feedback WHERE reviewer='DW-A02'").fetchone()


def test_a02_cannot_restart_when_existing_pr_checkpoint_changed(execution):
    store, actor, project, original, repo, coder, executor, runtime, analyst = failed_team(execution)
    assert runtime.process_one()
    executor._save(original['id'], pr_number=999)
    runtime.autonomy.deliver()
    assert store.detail(actor, original['id'])['job']['status']=='completed'
    assert store.detail(actor, analyst['id'])['job']['status']=='exception'
    assert len([entry for entry in store.jobs(actor, project['id']) if entry['worker_id']=='DW-A01'])==1
    with store.transaction() as db:
        assert not db.execute("SELECT 1 FROM automation_feedback WHERE reviewer='DW-A02'").fetchone()
    assert len(repo.prs)==1 and not repo.revisions


def test_a02_repeat_budget_yields_actionable_human_handoff(execution):
    store, actor, project, original, repo, coder, executor, runtime, analyst = failed_team(execution)
    # The persisted controller round reaches its cap. No repeated-job cycle is allowed.
    with store.transaction() as db:
        value=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(analyst['id'],)).fetchone()[0])
        value['automation_analysis_round']=2
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(value),analyst['id']))
    assert runtime.process_one()
    runtime.autonomy.deliver()
    receipt=next(entry for entry in runtime.autonomy.team.receipts(actor)['items'] if entry['from_job_id']==analyst['id'])
    assert receipt['target_kind']=='person' and receipt['target']=='pm'
    assert '2' in receipt['reason'] and initial_pr_url(repo) in receipt['reason']
    assert len([entry for entry in store.jobs(actor,project['id']) if entry['worker_id']=='DW-A01'])==1


def initial_pr_url(repo):
    return repo.prs[0]['url']
