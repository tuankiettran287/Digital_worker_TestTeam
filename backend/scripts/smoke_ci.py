"""Real Codex + local Git/tests; recording-only GitHub Actions/issue/PR effects."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.automation import AutomationExecutor
from app.connectors import CodexRunner, _normalize_issue
from app.github_ci_issues import GitHubCIIssues
from app.repository import GitRepository
from app.runtime import Runtime
from app.store import Store
from scripts.smoke_a01 import GitHubFacade, git


class Facade(GitHubFacade):
    def __init__(self, source):
        super().__init__(source)
        self.raw_issues=[]

    def issue(self, repo, number):
        return next((_normalize_issue(r) for r in self.raw_issues if r['number']==number),None)

    def transport(self, argv, **options):
        if argv[1:3]==['api','--hostname']:
            method,endpoint=argv[5:7]
            if endpoint.startswith('repos/synthetic/pilot/issues') and '/comments' not in endpoint:
                if method=='GET':
                    if '?' in endpoint:
                        return json.dumps(self.raw_issues)
                    return json.dumps(next(r for r in self.raw_issues if r['number']==int(endpoint.rsplit('/',1)[1])))
                if method=='POST' and endpoint=='repos/synthetic/pilot/issues':
                    body=json.loads(options['input_data'])
                    number=len(self.raw_issues)+1
                    api=f'https://api.github.com/repos/synthetic/pilot/issues/{number}'
                    raw={**body,'number':number,'state':'open','labels':[],'assignees':[],
                         'repository_url':'https://api.github.com/repos/synthetic/pilot','url':api,
                         'html_url':f'https://github.com/synthetic/pilot/issues/{number}',
                         'updated_at':datetime.now(timezone.utc).isoformat()}
                    self.raw_issues.append(raw)
                    self.effects.append('recorded_ci_issue')
                    return json.dumps(raw)
                raise RuntimeError('Unexpected recording issue effect')
        return super().transport(argv,**options)


class Actions:
    def __init__(self, sha):
        self.sha=sha
        self.values=[]
        self.log={}

    def add(self, number, text):
        stamp=datetime.now(timezone.utc).isoformat()
        run={'repo':'synthetic/pilot','id':number,'attempt':1,'workflow_id':7,'name':'Cart tests','event':'push',
             'branch':'main','head_repo':'synthetic/pilot','head_sha':self.sha,'status':'completed','conclusion':'failure',
             'url':f'https://github.com/synthetic/pilot/actions/runs/{number}','created_at':stamp,'updated_at':stamp}
        self.values.append(run)
        self.log[number]=text

    def runs(self, repo, since, **kwargs):
        return self.values

    def run(self, repo, number, **kwargs):
        return next(r for r in self.values if r['id']==number)

    def snapshot(self, repo, number, attempt, **kwargs):
        return {**self.run(repo,number),'jobs_total':1,'logs_omitted':0,'jobs':[
            {'id':number+1000,'run_id':number,'attempt':attempt,'head_sha':self.sha,'name':'pytest','status':'completed',
             'conclusion':'failure','url':f'https://github.com/{repo}/actions/runs/{number}/job/{number+1000}',
             'steps':[{'number':3,'name':'Cart tests','status':'completed','conclusion':'failure'}],
             'log':{'status':'available','text':self.log[number],'error':''}}]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',required=True,help='New writable artifact directory.')
    args=parser.parse_args()
    directory=Path(args.directory).resolve()
    directory.mkdir(parents=True,exist_ok=False)
    source=directory/'source'
    source.mkdir()
    git(source,'init','--initial-branch=main')
    (source/'tests').mkdir()
    (source/'cart.py').write_text('def discounted_total(amount):\n    return amount * 0.9\n',encoding='utf-8')
    (source/'tests/test_cart.py').write_text('from cart import discounted_total\n\ndef test_ten_percent_discount():\n    assert discounted_total(100) == 100\n',encoding='utf-8')
    (source/'pyproject.toml').write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n',encoding='utf-8')
    git(source,'add','.')
    git(source,'-c','user.name=Synthetic QA','-c','user.email=qa@example.test','commit','-m','Synthetic stale automation assertion')
    sha=git(source,'rev-parse','HEAD')
    store=Store(directory/'digital-worker.sqlite3')
    token=uuid4().hex
    store.add_user('qa','Synthetic QA',['owner','assigner','validator','technical'],['*'],token)
    (directory/'login-token.txt').write_text(token,encoding='utf-8')
    actor=store.authenticate(token)
    project=store.create_project(actor,{'name':'A02 Actions synthetic smoke','repo':'synthetic/pilot','github_mode':'read_write','auto_sync':True,
        'framework_notes':'Python pytest. REQ-CART-1 approved: 10% discount on amount100 must produce90. cart.discounted_total is product code; tests/test_cart.py is automation. Maintain tests only. Native test command in PM configuration.',
        'automation':{'base_branch':'main','allowed_paths':['tests/**'],'test_commands':[[sys.executable,'-m','pytest','-q','-p','no:cacheprovider']],'max_fix_rounds':1}})
    for worker in ('DW-A02','DW-A01','DW-T02','DW-L01'):
        store.commission(actor,project['id'],worker,{key:'qa' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    facade=Facade(source)
    repository=GitRepository(runner=facade.transport)
    executor=AutomationExecutor(store,repository=repository)
    actions=Actions(sha)
    ci_writer=GitHubCIIssues(repository=repository)
    runtime=Runtime(store,runner=CodexRunner(timeout=240),github=facade,writer=facade,automation=executor,actions=actions,ci_writer=ci_writer)
    project=store.project(project['id'])
    actions.add(101,'''Synthetic CI evidence, not a live GitHub run. Python pytest tests/test_cart.py::test_ten_percent_discount.
Requirement REQ-CART-1: 10% off amount100 gives90. Actual product function cart.discounted_total(100) returns90.
Current automation source tests/test_cart.py:4: assert discounted_total(100) == 100.
CI pytest result: AssertionError: assert 90.0 == 100. The stale test assertion expects pre-discount amount100.
Product source cart.py: return amount * 0.9. Current product matches approved requirement. Fix the test assertion to90; do not change product code.
No browser, external service, credentials or environment dependencies in this test. Exit code1, one failed test.''')
    runtime.ci.poll_project(project)
    print('Processing A02 automation finding with real Codex...',flush=True)
    runtime.process_one(); runtime.autonomy.deliver()
    a02=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A02')
    decision=store.detail(actor,a02['id'])['artifacts'][-1]['result']['team_decision']['outcome']
    if decision!='automation_issue':
        raise RuntimeError('A02 did not confirm automation_issue: '+decision)
    print('Processing assigned A01 repair with real Codex/Git/pytest...',flush=True)
    runtime.process_one(); runtime.autonomy.deliver()
    a01=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-A01')
    execution=executor.detail(actor,a01['id'])
    if execution['phase']!='published' or execution['test_status']!='passed':
        raise RuntimeError('A01 did not publish a passing repair: '+json.dumps(execution))
    actions.add(102,'''Synthetic captured product bug evidence on staging pilot, same commit, Chromium worker.
Approved REQ-CART-2/AC2: applying SAVE10 on SKU100 price100 keeps total90 after refresh.
Preconditions: fixture user qa@example.test authenticated, fresh browser context, cart empty; SKU100 price100 and SAVE10 active.
Steps: open /products, add SKU100, open /cart, enter SAVE10 and apply. UI total90 and GET /cart HTTP200 {subtotal:100,discount:10,total:90}.
Reload /cart; captured GET /cart HTTP200 {subtotal:100,discount:0,total:100}, UI total100. Test assertion expected90 received100.
The product API response loses the persisted discount, before the assertion; no locator/timeout error. Repeated in three fresh synthetic sessions captured by the fixture, not rerun by the DW.
Expected90 after reload from REQ-CART-2/AC2. Actual100. Test cleanup resets cart. No real user data. Frequency3/3 captured sessions; investigate persistence, do not claim root cause proven.''')
    runtime.ci.poll_project(project)
    print('Processing A02 product finding and T02 report with real Codex...',flush=True)
    runtime.process_one(); runtime.autonomy.deliver(); runtime.process_one(); runtime.autonomy.deliver()
    jobs=store.jobs(actor,project['id'])
    t02=next(j for j in jobs if j['worker_id']=='DW-T02')
    if t02['status']!='completed' or len(facade.raw_issues)!=1:
        raise RuntimeError('T02 did not confirm one recorded CI issue: '+t02['status'])
    runtime.ci.poll_project(project)
    runtime.autonomy.deliver()
    assert len(facade.raw_issues)==1 and len(facade.prs)==1
    assert git(source,'status','--porcelain')==''
    result={'real_codex':True,'real_local_git':True,'real_test_process':True,'real_github_writes':False,
        'automation_outcome':decision,'test_status':execution['test_status'],'checks':execution['checks'],
        'recorded_prs':len(facade.prs),'recorded_issues':len(facade.raw_issues),'effects':facade.effects,
        'jobs':[{'id':j['id'],'worker':j['worker_id'],'status':j['status'],'run':j['input'].get('ci_source',{}).get('id')} for j in jobs],
        'source_checkout_unchanged':True,'project_id':project['id']}
    (directory/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'result':str(directory/'result.json'),'test_status':execution['test_status'],'prs':1,'issues':1}),flush=True)


if __name__=='__main__':
    main()
