import copy
import json

import pytest

from test_automation_execution import execution
from app.pr_reviews import PullReviewMonitor
from app.runtime import Runtime
from app.store import DomainError


class Backlog:
    def issues(self,repo):
        return []


class Reviews:
    def __init__(self,repository):
        self.repository=repository
        self.values=[]
        self.status='open'
        self.merged=False
        self.head_override=None
        self.calls=0
        self.failure=False

    def snapshot(self,repo,number):
        self.calls+=1
        if self.failure:
            raise RuntimeError('Temporary review connection outage')
        branch=self.repository.pushes[-1][1]
        sha=self.head_override or self.repository.pushes[-1][2]
        return {'number':number,'url':f'https://github.com/{repo}/pull/{number}','state':self.status,'merged':self.merged,'draft':False,
                'head':{'repo':repo,'ref':branch,'sha':sha},'base':{'repo':repo,'ref':'main'},
                'author':{'login':'worker-bot','type':'User'},'reviews':copy.deepcopy(self.values)}

    def change(self,review_id,author='qa-lead',association='COLLABORATOR',body='Add zero boundary case'):
        commit=self.repository.pushes[-1][2]
        value={'id':review_id,'author':author,'author_type':'User','association':association,'state':'CHANGES_REQUESTED',
               'commit_id':commit,'submitted_at':f'2026-11-24T01:00:{review_id%60:02}Z','body':body,
               'url':f'https://github.com/org/repo/pull/17#pullrequestreview-{review_id}','comments':[]}
        self.values.append(value)
        return value


@pytest.fixture
def followup(execution):
    store,actor,project,job,repo,coder,executor=execution
    payload={**job['input'],'autonomy':{'team_workflow':True,'background_only':True,'project_version':project['version']}}
    with store.transaction() as db:
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(payload),job['id']))
    store.release(job['id'],job['claim_token'])
    reviews=Reviews(repo)
    runtime=Runtime(store,github=Backlog(),reviews=reviews,automation=executor)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    generate=coder.run
    def review_code(*args,**kwargs):
        result=generate(*args,**kwargs)
        if 'GitHub' in kwargs.get('feedback',''):
            filename='tests/test_generated.py'
            result['changes'][0]['content']=args[2][filename]['text']+'\ndef test_review_'+str(len(coder.calls))+'():\n    assert 0 == 0\n'
        return result
    coder.run=review_code
    return store,actor,project,job,repo,coder,executor,reviews,runtime


def poll(fixture):
    store,_,project,_,_,_,_,_,runtime=fixture
    runtime.pr_reviews.poll_project(store.project(project['id']))


def test_github_change_request_automatically_updates_same_pr(followup):
    store,actor,project,job,repo,coder,executor,reviews,runtime=followup
    review=reviews.change(1)
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='queued'
    runtime.process_one()
    runtime.autonomy.deliver()
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert len(repo.prs)==1 and len(repo.revisions)==1
    assert review['url'] in coder.calls[-1]['feedback']
    assert executor.detail(actor,job['id'])['review_watch']['status']=='updated'
    before=len(coder.calls)
    for _ in range(4):
        poll(followup)
        runtime.process_one()
    assert len(coder.calls)==before and len(repo.revisions)==1


def test_multiple_reviews_are_batched_without_losing_inline_context(followup):
    _,_,_,_,repo,coder,_,reviews,runtime=followup
    first=reviews.change(1,body='Add zero boundary case')
    first['comments']=[{'id':10,'author':'qa-lead','path':'tests/test_generated.py','line':2,'original_line':2,
                        'commit_id':first['commit_id'],'body':'Assert the exact expected total','url':'https://github.com/org/repo/pull/17#discussion_r10','updated_at':'2026-11-24T01:00:01Z'}]
    reviews.change(2,author='qa-second',body='Add a negative boundary case')
    poll(followup)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert len(repo.revisions)==1
    note=coder.calls[-1]['feedback']
    assert 'negative boundary' in note and 'zero boundary' in note and 'tests/test_generated.py' in note
    assert 'Assert the exact expected total' in note


@pytest.mark.parametrize('kind',['outsider','comment','bot'])
def test_untrusted_or_non_request_reviews_do_not_trigger_work(followup,kind):
    store,actor,_,job,_,coder,_,reviews,_=followup
    review=reviews.change(1)
    if kind=='outsider':
        review['association']='NONE'
    elif kind=='comment':
        review['state']='COMMENTED'
    else:
        review['author_type']='Bot'
    before=len(coder.calls)
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert len(coder.calls)==before


def test_explicit_reviewer_policy_can_be_added_without_invalidating_pr(followup):
    store,actor,project,job,_,_,_,reviews,_=followup
    reviews.change(1,author='external-qa',association='NONE')
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    updated=store.update_project(actor,project['id'],{**project,'automation':{**project['automation'],'reviewers':['EXTERNAL-QA']}})
    assert updated['version']==project['version']
    assert updated['review_policy_version']>project['review_policy_version']
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='queued'


def test_review_withdrawn_before_start_cancels_only_pending_revision(followup):
    store,actor,_,job,repo,coder,_,reviews,runtime=followup
    request=reviews.change(1)
    poll(followup)
    before=len(coder.calls)
    request['state']='DISMISSED'
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert runtime.process_one() is False
    assert len(coder.calls)==before and len(repo.revisions)==0
    assert any(r['status']=='received' for r in runtime.autonomy.team.receipts(actor)['items'])


def test_withdrawal_during_coding_blocks_push_and_revision(followup,monkeypatch):
    _,_,_,_,repo,coder,_,reviews,runtime=followup
    request=reviews.change(1)
    poll(followup)
    generate=coder.run
    def withdraw(*args,**kwargs):
        result=generate(*args,**kwargs)
        request['state']='DISMISSED'
        return result
    monkeypatch.setattr(coder,'run',withdraw)
    runtime.process_one()
    assert len(repo.pushes)==1 and not repo.revisions


@pytest.mark.parametrize('second_author',['qa-second','qa-lead'])
def test_review_arriving_during_execution_waits_then_is_processed(followup,monkeypatch,second_author):
    store,actor,_,job,repo,coder,_,reviews,runtime=followup
    reviews.change(1)
    poll(followup)
    generate=coder.run
    added=False
    def incoming(*args,**kwargs):
        nonlocal added
        result=generate(*args,**kwargs)
        if not added:
            added=True
            reviews.change(2,author=second_author,body='Reviewer asks for an additional assertion')
            poll(followup)
        return result
    monkeypatch.setattr(coder,'run',incoming)
    runtime.process_one()
    runtime.autonomy.deliver()
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='queued'
    runtime.process_one()
    runtime.autonomy.deliver()
    assert len(repo.prs)==1 and len(repo.revisions)==2
    assert 'additional assertion' in coder.calls[-1]['feedback']


@pytest.mark.parametrize('state',['approved','merged','closed'])
def test_approval_and_closure_are_observed_without_merging(followup,state):
    store,actor,_,job,repo,_,executor,reviews,_=followup
    if state=='approved':
        review=reviews.change(1)
        review['state']='APPROVED'
    else:
        reviews.status='closed'
        reviews.merged=state=='merged'
    poll(followup)
    assert executor.detail(actor,job['id'])['review_watch']['status']==state
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert len(repo.prs)==1 and not repo.revisions
    notifications=store.notifications(actor)['items']
    expected={'approved':'Đã nhận review chấp thuận','merged':'PR đã được merge','closed':'PR đã đóng'}[state]
    assert sum(item['title']==expected for item in notifications)==1
    poll(followup)
    assert sum(item['title']==expected for item in store.notifications(actor)['items'])==1


def test_pause_disable_rebind_and_changed_head_do_not_queue_work(followup):
    store,actor,project,job,_,_,executor,reviews,_=followup
    reviews.change(1)
    store.worker_state(actor,project['id'],'DW-A01','paused')
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    store.worker_state(actor,project['id'],'DW-A01','active')
    reviews.head_override='f'*40
    poll(followup)
    assert executor.detail(actor,job['id'])['review_watch']['status']=='needs_attention'
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    project=store.update_project(actor,project['id'],{**project,'automation':{**project['automation'],'monitor_reviews':False}})
    reviews.head_override=None
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    store.update_project(actor,project['id'],{**project,'repo':'org/other','automation':{**project['automation'],'monitor_reviews':True}})
    before=reviews.calls
    poll(followup)
    assert reviews.calls==before


def test_restart_does_not_duplicate_feedback_and_events_are_scoped(followup):
    store,actor,_,job,repo,coder,executor,reviews,_=followup
    reviews.change(1)
    poll(followup)
    runtime=Runtime(store,github=Backlog(),reviews=reviews,automation=executor)
    runtime.pr_reviews.poll_project(store.project(job['project_id']))
    runtime.process_one()
    runtime.autonomy.deliver()
    runtime.pr_reviews.poll_project(store.project(job['project_id']))
    assert len(repo.revisions)==1
    assert runtime.pr_reviews.detail(actor,job['id'])['events']
    with pytest.raises(DomainError):
        runtime.pr_reviews.detail({'id':'other','roles':['owner'],'projects':['another']},job['id'])


def test_pause_during_live_review_lookup_blocks_external_effect(followup,monkeypatch):
    store,actor,project,job,repo,_,executor,reviews,runtime=followup
    reviews.change(1)
    poll(followup)
    snapshot=reviews.snapshot
    paused=False
    def pause_while_reading(*args,**kwargs):
        nonlocal paused
        result=snapshot(*args,**kwargs)
        if executor._load(job['id'])['phase']=='pushing' and not paused:
            paused=True
            store.worker_state(actor,project['id'],'DW-A01','paused')
        return result
    monkeypatch.setattr(reviews,'snapshot',pause_while_reading)
    runtime.process_one()
    assert paused and len(repo.pushes)==1 and not repo.revisions


def test_historical_internal_review_does_not_block_later_github_rounds(followup):
    store,actor,_,job,repo,_,_,reviews,runtime=followup
    artifact=store.detail(actor,job['id'])['artifacts'][-1]
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='awaiting_review' WHERE id=?",(job['id'],))
        db.execute('UPDATE artifacts SET decision=NULL WHERE id=?',(artifact['id'],))
    store.review(actor,job['id'],artifact['id'],'revise','GitHub-style boundary feedback from internal validator',1)
    runtime.process_one()
    runtime.autonomy.deliver()
    reviews.change(1)
    poll(followup)
    runtime.process_one()
    runtime.autonomy.deliver()
    reviews.change(2,author='qa-second',body='Add another GitHub boundary check')
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='queued'
    runtime.process_one()
    runtime.autonomy.deliver()
    assert len(repo.revisions)==3


def test_withdrawing_one_reviewer_keeps_remaining_request(followup):
    _,_,_,_,repo,coder,_,reviews,runtime=followup
    first=reviews.change(1,body='Withdraw this request')
    reviews.change(2,author='qa-second',body='Keep this boundary request')
    poll(followup)
    first['state']='DISMISSED'
    poll(followup)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert len(repo.revisions)==1
    assert 'Keep this boundary request' in coder.calls[-1]['feedback']
    assert 'Withdraw this request' not in coder.calls[-1]['feedback']


def test_review_policy_values_and_scoped_read_endpoint(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.automation_policy import automation_policy
    for bad in ({'reviewers':['bad--login']},{'reviewers':'qa'},{'monitor_reviews':'true'}):
        with pytest.raises(ValueError):
            automation_policy(bad)
    with TestClient(create_app(data_dir=tmp_path,background=False)) as client:
        token=(tmp_path/'bootstrap-token.txt').read_text().strip()
        client.post('/api/login',json={'token':token}).raise_for_status()
        project=client.post('/api/projects',json={'name':'Review scope'}).json()
        assert project['automation']['monitor_reviews'] is True
        values={key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
        client.post('/api/projects/'+project['id']+'/workers/DW-T01/commission',json=values).raise_for_status()
        job=client.post('/api/projects/'+project['id']+'/jobs',json={'worker_id':'DW-T01','title':'Scope check','body':'AC1: login works'}).json()
        response=client.get('/api/jobs/'+job['id']+'/pr-reviews')
        assert response.status_code==200 and response.json()['events']==[]
        client.post('/api/logout').raise_for_status()
        assert client.get('/api/jobs/'+job['id']+'/pr-reviews').status_code==401


def test_inline_anchor_movement_does_not_replay_applied_review(followup):
    store,actor,_,job,repo,coder,_,reviews,runtime=followup
    review=reviews.change(1)
    review['comments']=[{'id':10,'author':'qa-lead','path':'tests/test_generated.py','line':2,'original_line':2,
                         'commit_id':review['commit_id'],'body':'Use the exact total','url':'https://github.com/org/repo/pull/17#discussion_r10','updated_at':'2026-11-24T01:00:01Z'}]
    poll(followup)
    runtime.process_one()
    runtime.autonomy.deliver()
    poll(followup)
    count=len(coder.calls)
    review['comments'][0].update(line=None,commit_id=repo.pushes[-1][2],updated_at='2026-11-24T01:10:00Z')
    review['association']='OWNER'
    poll(followup)
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert len(coder.calls)==count and len(repo.revisions)==1


def test_same_approval_after_connection_error_is_not_notified_twice(followup):
    store,actor,_,_,_,_,_,reviews,_=followup
    reviews.change(1)['state']='APPROVED'
    poll(followup)
    reviews.failure=True
    poll(followup)
    reviews.failure=False
    poll(followup)
    assert sum(item['title']=='Đã nhận review chấp thuận' for item in store.notifications(actor)['items'])==1


def test_approval_for_previous_commit_does_not_approve_current_head(followup):
    _,actor,_,job,_,_,executor,reviews,_=followup
    review=reviews.change(1)
    review.update(state='APPROVED',commit_id='e'*40)
    poll(followup)
    assert executor.detail(actor,job['id'])['review_watch']['status']=='waiting'


def test_withdrawal_restores_manual_review_gate_instead_of_completing(execution):
    store,actor,project,job,repo,_,executor=execution
    result=executor.execute(job,job['input'],project)
    store.finish(job['id'],job['claim_token'],result)
    assert store.detail(actor,job['id'])['job']['status']=='awaiting_review'
    reviews=Reviews(repo)
    runtime=Runtime(store,github=Backlog(),reviews=reviews,automation=executor)
    request=reviews.change(1)
    runtime.pr_reviews.poll_project(project)
    assert store.detail(actor,job['id'])['job']['status']=='queued'
    request['state']='DISMISSED'
    runtime.pr_reviews.poll_project(project)
    restored=store.detail(actor,job['id'])['job']
    assert restored['status']=='awaiting_review'
    assert not restored['input'].get('autonomy',{}).get('team_workflow')
