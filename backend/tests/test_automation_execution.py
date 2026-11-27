import hashlib
import json
import subprocess
import sys
import threading
from datetime import datetime,timezone
from pathlib import Path

import pytest

from app.automation import AutomationExecutor
from app.store import Store
from app.test_execution import CommandRunner


def git(path,*args):
    result=subprocess.run(['git','-C',str(path),*args],capture_output=True,text=True,check=True)
    return result.stdout.strip()


class LocalRepository:
    def __init__(self,source):
        self.source=source
        self.pushes=[]
        self.prs=[]
        self.revisions=[]

    def prepare(self,repo,workspace,branch,base_branch='',cancel_event=None,before_effect=None):
        if before_effect:
            before_effect()
        if not (workspace/'.git').exists():
            subprocess.run(['git','clone','--quiet',str(self.source),str(workspace)],check=True,capture_output=True)
            git(workspace,'switch','-c',branch)
        return {'base_branch':base_branch or 'main','base_commit':git(self.source,'rev-parse','HEAD'),'branch':branch}

    def status(self,workspace):
        return {'tracked':git(workspace,'diff','--name-only','HEAD').splitlines(),
                'untracked':git(workspace,'ls-files','--others','--exclude-standard').splitlines()}

    def diff(self,workspace):
        return git(workspace,'diff','HEAD')

    def head(self,workspace):
        return git(workspace,'rev-parse','HEAD')

    def commit(self,workspace,paths,message,cancel_event=None,before_effect=None):
        if before_effect:
            before_effect()
        git(workspace,'add','--',*paths)
        if git(workspace,'diff','--cached','--name-only'):
            git(workspace,'-c','user.name=DW A01','-c','user.email=dw@example.test','commit','--quiet','-m',message)
        return self.head(workspace)

    def push(self,repo,workspace,branch,commit,cancel_event=None,before_effect=None):
        before_effect()
        self.pushes.append((repo,branch,commit))
        return commit

    def publish_pr(self,repo,branch,base_branch,commit,title,body,draft,operation_id,cancel_event=None,before_effect=None):
        before_effect()
        result={'number':17,'url':f'https://github.com/{repo}/pull/17','draft':draft,'head_sha':commit}
        self.prs.append({'body':body,'title':title,'operation_id':operation_id,**result})
        return result

    def revise_pr(self,repo,number,branch,base_branch,commit,report,draft,operation_id,revision_id,cancel_event=None,before_effect=None):
        before_effect()
        self.revisions.append({'number':number,'report':report,'revision_id':revision_id,'commit':commit})
        return {'number':number,'url':f'https://github.com/{repo}/pull/{number}','draft':draft,'head_sha':commit,
                'comment_url':f'https://github.com/{repo}/pull/{number}#issuecomment-2'}


class Coder:
    def __init__(self,repair=True):
        self.calls=[]
        self.repair=repair

    def run(self,payload,repository,files,framework_notes='',feedback='',cancel_event=None):
        self.calls.append({'repository':repository,'files':files,'feedback':feedback})
        filename='tests/test_generated.py'
        content='def test_discount():\n    assert 90 == 90\n' if len(self.calls)>1 and self.repair else 'def test_discount():\n    assert 90 == 100\n'
        source=files.get(filename)
        return {'summary':'Implemented discount test','markdown':'Maps approved TC-1 to actual assertions.','missing_information':[],
                'evidence':['TC-1',filename],'read_requests':[],
                'changes':[{'path':filename,'base_sha256':source['sha256'] if source else '', 'content':content}]}


@pytest.fixture
def execution(tmp_path):
    source=tmp_path/'source'
    source.mkdir()
    git(source,'init','--initial-branch=main')
    (source/'tests').mkdir()
    (source/'tests/test_existing.py').write_text('def test_existing():\n    assert True\n',encoding='utf-8')
    (source/'README.md').write_text('Synthetic automation repo',encoding='utf-8')
    git(source,'add','.')
    git(source,'-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','-m','Initial tests')
    store=Store(tmp_path/'state/pilot.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'token')
    actor=store.authenticate('token')
    project=store.create_project(actor,{'name':'Automation pilot','repo':'org/repo','github_mode':'read_write','framework_notes':'Pytest, tests/*.py, TC-1 discount expected90',
                                        'auto_sync':True,'automation':{'test_commands':[[sys.executable,'-m','pytest','-q','-p','no:cacheprovider']], 'max_fix_rounds':2}})
    store.commission(actor,project['id'],'DW-A01',{k:'pm' for k in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    job=store.enqueue(project['id'],'DW-A01','Implement TC-1',{'approved_testcase':True,'body':'TC-1: cart discount stays90.'},'manual','task','1','','pm')
    job=store.claim()
    repository=LocalRepository(source)
    coder=Coder()
    executor=AutomationExecutor(store,coder=coder,repository=repository)
    return store,actor,project,job,repository,coder,executor


def test_actual_code_test_repair_commit_and_pr(execution):
    store,actor,project,job,repo,coder,executor=execution
    result=executor.execute(job,job['input'],project)
    run=executor.detail(actor,job['id'])
    assert result['missing_information']==[]
    assert result['execution']['pr_url']=='https://github.com/org/repo/pull/17'
    assert run['phase']=='published' and run['test_status']=='passed'
    assert run['fix_round']==1 and len(coder.calls)==2
    assert any(check['exit_code']==1 for check in run['checks'])
    assert run['checks'][-1]['exit_code']==0
    assert repo.prs[0]['draft'] is False
    assert repo.prs[0]['head_sha']==run['commit_sha']
    assert git(repo.source,'status','--porcelain')==''  # Original checkout untouched.
    assert 'assert 90 == 90' in (Path(run['workspace'])/'tests/test_generated.py').read_text()
    assert 'pytest' in repo.prs[0]['body'] and 'Closes #' not in repo.prs[0]['body']


@pytest.mark.parametrize('mismatch',['commit','branch'])
def test_ci_repair_requires_the_failed_source_base(execution,mismatch):
    from app.ci_monitor import ActionsMonitor
    store,actor,project,job,repo,coder,executor=execution
    stamp=datetime.now(timezone.utc).isoformat()
    source={'repo':'org/repo','id':101,'attempt':1,'workflow_id':7,'name':'CI','event':'push',
            'branch':'feature' if mismatch=='branch' else 'main','head_repo':'org/repo',
            'head_sha':'a'*40 if mismatch=='commit' else git(repo.source,'rev-parse','HEAD'),
            'status':'completed','conclusion':'failure','url':'https://github.com/org/repo/actions/runs/101',
            'created_at':stamp,'updated_at':stamp}
    monitor=ActionsMonitor(store)
    monitor._observe(project,source)
    job['input']['ci_source']=source
    with store.transaction() as db:
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(job['input']),job['id']))
    result=executor.execute(job,job['input'],project)
    assert result['missing_information']
    assert not coder.calls and not repo.pushes and not repo.prs


def test_failed_tests_create_draft_with_real_failure_evidence(execution):
    store,actor,project,job,repo,coder,executor=execution
    coder.repair=False
    result=executor.execute(job,job['input'],project)
    assert result['execution']['test_status']=='failed'
    assert repo.prs[0]['draft'] is True
    assert result['execution']['fix_round']==2
    assert all(check['exit_code']==1 for check in result['execution']['checks'] if check['kind']=='test')
    assert 'AssertionError' in repo.prs[0]['body']


def test_completed_execution_is_reused_without_new_ai_tests_or_pr(execution):
    store,actor,project,job,repo,coder,executor=execution
    first=executor.execute(job,job['input'],project)
    count=len(coder.calls)
    second=executor.execute(job,job['input'],project)
    assert second['execution']['pr_url']==first['execution']['pr_url']
    assert len(coder.calls)==count and len(repo.prs)==1 and len(repo.pushes)==1


def test_restart_after_commit_before_ledger_save_keeps_commit_and_opens_pr(execution,monkeypatch):
    store,actor,project,job,repo,coder,executor=execution
    save=executor._save
    crashed=False
    def crash_once(job_id,*args,**values):
        nonlocal crashed
        if values.get('commit_sha') and not crashed:
            crashed=True
            raise RuntimeError('Synthetic process exit after commit')
        return save(job_id,*args,**values)
    monkeypatch.setattr(executor,'_save',crash_once)
    with pytest.raises(RuntimeError,match='after commit'):
        executor.execute(job,job['input'],project)
    run=executor.detail(actor,job['id'])
    actual_commit=git(Path(run['workspace']),'rev-parse','HEAD')
    calls=len(coder.calls)
    monkeypatch.setattr(executor,'_save',save)
    result=executor.execute(job,job['input'],project)
    assert result['execution']['commit_sha']==actual_commit
    assert len(coder.calls)==calls and len(repo.prs)==1


def test_restart_after_patch_application_reuses_pending_changes(execution,monkeypatch):
    from app.a01_codegen import CodeContext
    store,actor,project,job,_,coder,executor=execution
    apply=CodeContext.apply
    crashed=False
    def crash_once(context,changes):
        nonlocal crashed
        result=apply(context,changes)
        if changes and not crashed:
            crashed=True
            raise RuntimeError('Synthetic exit after file write')
        return result
    monkeypatch.setattr(CodeContext,'apply',crash_once)
    with pytest.raises(RuntimeError,match='after file write'):
        executor.execute(job,job['input'],project)
    assert len(coder.calls)==1
    monkeypatch.setattr(CodeContext,'apply',apply)
    result=executor.execute(job,job['input'],project)
    assert result['execution']['test_status']=='passed'
    assert len(coder.calls)==2  # Initial patch recovered; only one real repair call.


def test_lost_pr_response_reuses_exact_frozen_publication_intent(execution,monkeypatch):
    store,actor,project,job,repo,coder,executor=execution
    publish=repo.publish_pr
    sent=[]
    def lose_once(*args,**kwargs):
        body=args[5]
        sent.append(body)
        if not repo.prs:
            publish(*args,**kwargs)
            raise RuntimeError('GitHub temporarily unavailable after PR POST')
        assert body==repo.prs[0]['body']
        return {k:repo.prs[0][k] for k in ('number','url','draft','head_sha')}
    monkeypatch.setattr(repo,'publish_pr',lose_once)
    with pytest.raises(RuntimeError,match='after PR POST'):
        executor.execute(job,job['input'],project)
    count=len(coder.calls)
    result=executor.execute(job,job['input'],project)
    assert result['execution']['pr_url'].endswith('/17')
    assert sent[0]==sent[1] and 'temporarily unavailable' not in sent[1]
    assert len(repo.prs)==1 and len(coder.calls)==count


def test_test_process_cannot_smuggle_a_commit_outside_recorded_patch(execution,monkeypatch):
    store,actor,project,job,repo,_,executor=execution
    run_command=executor.commands.run
    changed=False
    def commit_unrelated(*args,**kwargs):
        nonlocal changed
        result=run_command(*args,**kwargs)
        if not changed:
            changed=True
            workspace=Path(kwargs['cwd'])
            (workspace/'README.md').write_text('Unexpected committed change',encoding='utf-8')
            git(workspace,'add','README.md')
            git(workspace,'-c','user.name=Fixture test','-c','user.email=test@example.test','commit','-m','Unexpected test-side commit')
        return result
    monkeypatch.setattr(executor.commands,'run',commit_unrelated)
    result=executor.execute(job,job['input'],project)
    assert result['missing_information']
    assert executor.detail(actor,job['id'])['phase']=='blocked'
    assert not repo.pushes and not repo.prs


def test_superseded_test_approval_blocks_handoff_before_push(execution,monkeypatch):
    store,actor,project,job,repo,_,executor=execution
    appointment={k:'pm' for k in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor,project['id'],'DW-T01',appointment)
    origin=store.enqueue(project['id'],'DW-T01','Original testcase',{'body':'TC-1: total90'},'manual','story','1','','pm')
    claimed=store.claim()
    store.finish(origin['id'],claimed['claim_token'],{'summary':'TC1','markdown':'TC-1: total90','missing_information':[],'evidence':['REQ-1']})
    artifact=store.detail(actor,origin['id'])['artifacts'][-1]
    store.review(actor,origin['id'],artifact['id'],'approve','Approved exact testcase',1)
    payload={**job['input'],'origin_job_id':origin['id'],'origin_artifact_id':artifact['id']}
    with store.transaction() as db:
        db.execute("UPDATE jobs SET source_kind='handoff',input=? WHERE id=?",(json.dumps(payload),job['id']))
    job=store.detail(actor,job['id'])['job']
    commit=repo.commit
    def revoke_after_commit(*args,**kwargs):
        value=commit(*args,**kwargs)
        store.enqueue(project['id'],'DW-T01','Changed testcase',{'body':'TC-1: total80'},'manual','story','2','','pm')
        return value
    monkeypatch.setattr(repo,'commit',revoke_after_commit)
    with pytest.raises(RuntimeError,match='Nguồn bàn giao'):
        executor.execute(job,payload,project)
    assert not repo.pushes and not repo.prs


def test_human_review_revision_updates_same_branch_and_pr(execution,monkeypatch):
    store,actor,project,job,repo,coder,executor=execution
    first=executor.execute(job,job['input'],project)
    store.finish(job['id'],job['claim_token'],first)
    artifact=store.detail(actor,job['id'])['artifacts'][-1]
    store.review(actor,job['id'],artifact['id'],'revise','Add zero boundary case',1)
    revised=store.claim()
    generate=coder.run
    def boundary(*args,**kwargs):
        result=generate(*args,**kwargs)
        if 'Add zero boundary case' in kwargs.get('feedback',''):
            result['changes'][0]['content']+='\ndef test_zero_boundary():\n    assert 0 == 0\n'
        return result
    monkeypatch.setattr(coder,'run',boundary)
    second=executor.execute(revised,revised['input'],project)
    assert second['execution']['pr_url']==first['execution']['pr_url']
    assert second['execution']['branch']==first['execution']['branch']
    assert second['execution']['commit_sha']!=first['execution']['commit_sha']
    assert len(repo.prs)==1 and len(repo.revisions)==1
    assert 'Add zero boundary case' in coder.calls[-1]['feedback']
    assert second['execution']['revision_round']==1 and second['execution']['test_status']=='passed'


def test_autonomous_human_receipt_returns_script_to_same_pr(execution,monkeypatch):
    from app.runtime import Runtime
    store,actor,project,job,repo,coder,executor=execution
    payload={**job['input'],'autonomy':{'team_workflow':True,'background_only':True,'project_version':project['version']}}
    with store.transaction() as db:
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(payload),job['id']))
    store.release(job['id'],job['claim_token'])
    runtime=Runtime(store)
    runtime.automation=executor
    assert runtime.process_one()
    runtime.autonomy.deliver()
    first=next(r for r in runtime.autonomy.team.receipts(actor)['items'] if r['from_job_id']==job['id'])
    assert first['target_kind']=='person'
    runtime.autonomy.team.receipt_action(actor,first['id'],'revise','Add zero boundary case')
    generate=coder.run
    def boundary(*args,**kwargs):
        result=generate(*args,**kwargs)
        if 'Add zero boundary case' in kwargs.get('feedback',''):
            result['changes'][0]['content']+='\ndef test_zero_boundary():\n    assert 0 == 0\n'
        return result
    monkeypatch.setattr(coder,'run',boundary)
    runtime.process_one()
    runtime.autonomy.deliver()
    assert store.detail(actor,job['id'])['job']['status']=='completed'
    assert len(repo.prs)==1 and len(repo.revisions)==1
    receipts=runtime.autonomy.team.receipts(actor)['items']
    assert next(r for r in receipts if r['id']==first['id'])['status']=='returned'
    assert any(r['status']=='received' and r['id']!=first['id'] for r in receipts)


def test_failed_execution_hands_real_checks_and_pr_to_a02(execution):
    from app.runtime import Runtime
    store,actor,project,job,repo,coder,executor=execution
    coder.repair=False
    store.commission(actor,project['id'],'DW-A02',{k:'pm' for k in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    with store.transaction() as db:
        payload={**job['input'],'autonomy':{'team_workflow':True,'background_only':True,'project_version':project['version']}}
        db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(payload),job['id']))
    store.release(job['id'],job['claim_token'])
    runtime=Runtime(store)
    runtime.automation=executor
    runtime.process_one()
    runtime.autonomy.deliver()
    failure=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A02')
    evidence=failure['input']['automation_execution']
    assert evidence['pr_url']==repo.prs[0]['url']
    assert evidence['test_status']=='failed' and evidence['checks'][-1]['exit_code']==1
    assert failure['input']['task_kind']=='failure_analysis'


def test_pr_report_remains_bounded_with_large_check_history(execution):
    _,_,project,job,_,_,executor=execution
    run=executor._ensure(job,project)
    run.update(commit_sha='a'*40,code_markdown='Implementation detail\n'*6000,test_status='failed',changed_files=['tests/test_'+str(i)+'.py' for i in range(100)])
    run['checks']=[{'argv':['pytest','tests/large.py'],'status':'failed','exit_code':1,'round':i//15,'revision_round':0,
                    'tail':'x'*12000+'\nAssertionError: expected90 received100'} for i in range(75)]
    report=executor._pr_report(run)
    assert len(report)<=55000 and 'AssertionError' in report


def test_retry_after_commit_preserves_tested_commit_without_regenerating(execution,monkeypatch):
    store,actor,project,job,repo,coder,executor=execution
    save=executor._save
    crashed=False
    def fail_before_push(job_id,*args,**values):
        nonlocal crashed
        if values.get('phase')=='pushing' and not crashed:
            crashed=True
            raise RuntimeError('Transient failure before push intent')
        return save(job_id,*args,**values)
    monkeypatch.setattr(executor,'_save',fail_before_push)
    with pytest.raises(RuntimeError,match='before push'):
        executor.execute(job,job['input'],project)
    old=executor.detail(actor,job['id'])
    assert old['commit_sha'] and not old['remote_effect']
    count=len(coder.calls)
    store.fail(job['id'],job['claim_token'],'Synthetic infrastructure failure')
    executor.prepare_retry(actor,job['id'],'Infrastructure restored; continue same verified commit.')
    store.retry(actor,job['id'],'Infrastructure restored; continue same verified commit.')
    current=store.claim()
    monkeypatch.setattr(executor,'_save',save)
    result=executor.execute(current,current['input'],project)
    assert result['execution']['commit_sha']==old['commit_sha']
    assert len(coder.calls)==count
    assert git(Path(old['workspace']),'status','--porcelain')==''


def test_clarification_after_revision_with_no_changes_runs_coder_again(execution,monkeypatch):
    store,actor,project,job,repo,coder,executor=execution
    initial=executor.execute(job,job['input'],project)
    store.finish(job['id'],job['claim_token'],initial)
    artifact=store.detail(actor,job['id'])['artifacts'][-1]
    store.review(actor,job['id'],artifact['id'],'revise','Add boundary coverage',1)
    revised=store.claim()
    blocked=executor.execute(revised,revised['input'],project)
    assert blocked['missing_information']
    store.finish(job['id'],revised['claim_token'],blocked)
    count=len(coder.calls)
    note='Add zero boundary case explicitly with an independent assertion.'
    executor.prepare_retry(actor,job['id'],note)
    store.retry(actor,job['id'],note)
    current=store.claim()
    generate=coder.run
    def boundary(*args,**kwargs):
        result=generate(*args,**kwargs)
        if 'zero boundary' in kwargs.get('feedback',''):
            result['changes'][0]['content']+='\ndef test_zero_boundary():\n    assert 0 == 0\n'
        return result
    monkeypatch.setattr(coder,'run',boundary)
    result=executor.execute(current,current['input'],project)
    assert len(coder.calls)==count+1
    assert result['execution']['pr_url']==initial['execution']['pr_url']
    assert len(repo.prs)==1 and len(repo.revisions)==1


def test_pause_or_rebind_before_publication_preserves_run_but_blocks_effect(execution,monkeypatch):
    store,actor,project,job,repo,_,executor=execution
    original=repo.commit
    def commit_then_pause(*args,**kwargs):
        value=original(*args,**kwargs)
        store.worker_state(actor,project['id'],'DW-A01','paused')
        return value
    monkeypatch.setattr(repo,'commit',commit_then_pause)
    with pytest.raises(RuntimeError):
        executor.execute(job,job['input'],project)
    assert not repo.pushes and not repo.prs
    assert executor.detail(actor,job['id'])['commit_sha']


def test_check_logs_are_scoped_and_redacted(execution):
    store,actor,project,job,_,_,executor=execution
    project['automation']['test_commands']=[[sys.executable,'-c','print("password=syntheticSecret")']]
    executor.execute(job,job['input'],project)
    check=executor.detail(actor,job['id'])['checks'][-1]
    assert check['log_url'].startswith('/api/jobs/'+job['id']+'/')
    content=executor.log(actor,job['id'],check['id'])
    assert 'syntheticSecret' not in content and '[redacted]' in content
    other={'id':'other','roles':['validator'],'projects':['other-project']}
    with pytest.raises(Exception):
        executor.log(other,job['id'],check['id'])


def test_real_command_timeout_and_cancellation_are_recorded(tmp_path):
    runner=CommandRunner()
    result=runner.run([sys.executable,'-c','import time; time.sleep(20)'],cwd=tmp_path,log_path=tmp_path/'timeout.log',timeout=.15)
    assert result['status']=='timeout' and result['exit_code'] is None
    cancel=threading.Event()
    cancel.set()
    result=runner.run([sys.executable,'-c','raise RuntimeError("must not start")'],cwd=tmp_path,log_path=tmp_path/'cancel.log',timeout=5,cancel_event=cancel)
    assert result['status']=='cancelled'


def test_relative_test_executable_resolves_from_project_workdir(tmp_path,monkeypatch):
    seen=[]
    def which(value):
        seen.append(value)
        return value
    monkeypatch.setattr('app.test_execution.shutil.which',which)
    resolved=CommandRunner.command(['./tools/test-runner.exe','--verify'],cwd=tmp_path)
    assert Path(resolved[0])==tmp_path/'tools/test-runner.exe'
    assert seen==[str((tmp_path/'tools/test-runner.exe').resolve())]


def test_automation_policy_validates_scope_and_command_argv(tmp_path):
    store=Store(tmp_path/'policy.sqlite3')
    store.add_user('pm','PM',['owner'],['*'],'token')
    actor=store.authenticate('token')
    for config in ({'test_commands':['pytest -q']},{'workdir':'../outside'},{'allowed_paths':['../outside/**']},{'max_fix_rounds':50}):
        with pytest.raises(Exception):
            store.create_project(actor,{'name':'Invalid','automation':config})
