"""Verify real Codex, local Git and test processes with a recording GitHub facade."""

import json
import argparse
import shutil
import subprocess
import sys
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from app.automation import AutomationExecutor
from app.repository import GitRepository
from app.runtime import Runtime
from app.store import Store


class GitHubFacade:
    def __init__(self,source):
        self.source=source
        self.values=[]
        self.remote_sha=None
        self.prs=[]
        self.effects=[]
        self.adapter=None
        self.review_values=[]
        self.comments=[]

    def issues(self,repo):
        return self.values

    def snapshot(self,repo,number):
        pr=self.prs[0]
        return {'number':number,'url':pr['html_url'],'state':pr['state'],'merged':False,'draft':pr['draft'],
                'head':{'repo':repo,'ref':pr['head']['ref'],'sha':self.remote_sha},'base':{'repo':repo,'ref':pr['base']['ref']},
                'author':{'login':'worker-bot','type':'User'},'reviews':json.loads(json.dumps(self.review_values))}

    def transport(self,argv,**options):
        if Path(argv[0]).stem.casefold()=='gh':
            if argv[1:3]==['pr','ready']:
                self.prs[0]['draft']='--undo' in argv
                self.effects.append('recorded_review_state')
                return ''
            if argv[1:3]==['repo','clone']:
                destination=Path(argv[4])
                GitRepository._native([shutil.which('git'),'clone','--no-checkout',str(self.source),str(destination)],cwd=destination.parent)
                GitRepository._native([shutil.which('git'),'remote','set-url','origin','https://github.com/synthetic/pilot.git'],cwd=destination)
                self.effects.append('local_clone')
                return ''
            method,endpoint=argv[3:5]
            route=urlsplit(endpoint)
            if endpoint=='repos/synthetic/pilot':
                return json.dumps({'default_branch':'main'})
            prefix='repos/synthetic/pilot/git/ref/heads/'
            if route.path.startswith(prefix):
                return json.dumps({'ref':'refs/heads/'+route.path[len(prefix):],'object':{'sha':self.remote_sha}})
            if route.path=='repos/synthetic/pilot/pulls':
                if method=='GET':
                    return json.dumps(self.prs)
                data=json.loads(options['input_data'])
                self.prs.append({'number':1,'html_url':'https://github.com/synthetic/pilot/pull/1','state':'open',
                                 'title':data['title'],'body':data['body'],'draft':data['draft'],
                                 'head':{'ref':data['head'],'sha':self.remote_sha,'repo':{'full_name':'synthetic/pilot'}},
                                 'base':{'ref':data['base'],'repo':{'full_name':'synthetic/pilot'}}})
                self.effects.append('recorded_pr')
                return json.dumps(self.prs[-1])
            if route.path=='repos/synthetic/pilot/pulls/1':
                return json.dumps(self.prs[0])
            if route.path=='repos/synthetic/pilot/issues/1/comments':
                if method=='GET':
                    return json.dumps(self.comments)
                data=json.loads(options['input_data'])
                number=len(self.comments)+1
                self.comments.append({'id':number,'body':data['body'],'html_url':f'https://github.com/synthetic/pilot/pull/1#issuecomment-{number}'})
                self.effects.append('recorded_revision_comment')
                return json.dumps(self.comments[-1])
            raise RuntimeError('Unexpected synthetic API route: '+endpoint)
        if 'ls-remote' in argv:
            return '' if not self.remote_sha else self.remote_sha+'\t'+argv[-1]+'\n'
        if 'push' in argv:
            self.remote_sha=argv[-1].split(':')[0]
            if self.prs:
                self.prs[0]['head']['sha']=self.remote_sha
            self.effects.append('recorded_push')
            return ''
        return GitRepository._native(argv,**options)

    def publish_work(self,**values):
        values['before_write']()
        self.effects.append('recorded_handoff_comment')
        return {'url':values['expected_source']['url'],'body_applied':True,'assignee':values['target'],'operation_id':values['operation_id']}


def git(path,*args):
    return GitRepository._native([shutil.which('git'),*args],cwd=path).strip()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review',action='store_true',help='Also receive a synthetic GitHub review and update the same PR.')
    args=parser.parse_args()
    directory=Path('data/qa')/('a01-code-'+uuid4().hex[:10])
    source=(directory/'source').resolve()
    source.mkdir(parents=True)
    git(source,'init','--initial-branch=main')
    (source/'tests').mkdir()
    (source/'cart.py').write_text('''class Cart:
    def __init__(self, items=None, coupon=None):
        self.items = list(items or [])
        self.coupon = coupon

    def add(self, price):
        self.items.append(price)

    def apply_coupon(self, code):
        if code != "SAVE10":
            raise ValueError("Invalid coupon")
        self.coupon = code

    def total(self):
        subtotal = sum(self.items)
        return subtotal * 90 // 100 if self.coupon == "SAVE10" else subtotal

    def reload(self):
        return Cart(self.items, self.coupon)
''',encoding='utf-8')
    (source/'tests/conftest.py').write_text('import pytest\nfrom cart import Cart\n\n@pytest.fixture\ndef cart():\n    return Cart()\n',encoding='utf-8')
    (source/'tests/test_existing.py').write_text('def test_empty_cart(cart):\n    assert cart.total() == 0\n',encoding='utf-8')
    (source/'README.md').write_text('Synthetic pytest automation project. Product behavior in cart.py; existing fixture in tests/conftest.py. Add tests under tests/; preserve existing behavior. No browser or network required.',encoding='utf-8')
    git(source,'add','.')
    git(source,'-c','user.name=Synthetic Fixture','-c','user.email=fixture@example.test','commit','-m','Initial product and test fixture')
    store=Store(directory/'state/digital-worker.sqlite3')
    store.add_user('pm','Synthetic PM',['owner','assigner','validator','technical'],['*'],uuid4().hex)
    actor={'id':'pm','roles':['owner','assigner','validator','technical'],'projects':['*']}
    project=store.create_project(actor,{'name':'A01 actual code smoke','repo':'synthetic/pilot','github_mode':'read_write','auto_sync':True,
                                      'framework_notes':'Python pytest. Read actual cart.py and tests/conftest.py, reuse cart fixture. Keep exact approved expectations. New test files tests/test_cart_discount.py. No external app/browser/network.',
                                      'automation':{'test_commands':[[sys.executable,'-m','pytest','-q','-p','no:cacheprovider']], 'max_fix_rounds':2}})
    store.commission(actor,project['id'],'DW-A01',{key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    facade=GitHubFacade(source)
    backend=GitRepository(runner=facade.transport)
    facade.adapter=backend
    runtime=Runtime(store,github=facade,writer=facade,reviews=facade if args.review else None)
    runtime.automation=AutomationExecutor(store,repository=backend,source_reader=runtime.read_source,review_guard=runtime.pr_reviews.guard)
    runtime.tick()
    stamp=datetime.now(timezone.utc).isoformat()
    facade.values=[{'number':1,'title':'Automate approved discount persistence testcase','labels':['automation','dw:approved-testcase'],
                    'body':'Synthetic Test Lead approved TC-CART-1 and TC-CART-2 for automation. TC-CART-1: fresh cart, add item100, apply SAVE10, total must be90; reload via existing Cart.reload and total still90, one item remains. TC-CART-2: fresh cart, add100, invalid coupon BAD must raise ValueError and total stay100. Read actual code/fixture and add concrete pytest tests. Do not change product code or weaken expected totals. Data is synthetic; no real system.',
                    'url':'https://github.com/synthetic/pilot/issues/1','updated_at':stamp,'created_at':stamp}]
    runtime.next_sync.clear()
    for _ in range(5):
        runtime.tick()
        processed=runtime.process_one()
        runtime.tick()
        jobs=store.jobs(actor,project['id'])
        if jobs and all(job['status'] in ('completed','needs_input','exception') for job in jobs) or not processed:
            break
    job=store.jobs(actor,project['id'])[0]
    if args.review and job['status']=='completed':
        facade.review_values=[{'id':101,'author':'qa-lead','author_type':'User','association':'COLLABORATOR','state':'CHANGES_REQUESTED',
                               'commit_id':facade.remote_sha,'submitted_at':datetime.now(timezone.utc).isoformat(),
                               'body':'Bổ sung kiểm thử cho cùng quy tắc TC-CART-1: thêm hai sản phẩm giá100 và50, áp SAVE10, xác minh total135; sau hai lần reload vẫn135 và còn đủ2 sản phẩm. Dùng cart fixture hiện có, giữ hai test đã triển khai, không sửa cart.py.',
                               'url':'https://github.com/synthetic/pilot/pull/1#pullrequestreview-101','comments':[]}]
        runtime.next_reviews.clear()
        for _ in range(6):
            runtime.tick()
            processed=runtime.process_one()
            runtime.tick()
            job=store.jobs(actor,project['id'])[0]
            if job['status'] in ('needs_input','exception') or job['status']=='completed' and facade.comments or not processed:
                break
    run=runtime.automation.detail(actor,job['id'])
    result={'real_codex':True,'real_local_git':True,'real_test_process':True,'real_github_writes':False,
            'job_status':job['status'],'run':run,'facade_effects':facade.effects,'recorded_prs':facade.prs,
            'source_unchanged':git(source,'status','--porcelain')=='','job_id':job['id'],'project_id':project['id'],
            'review_requested':args.review,'revision_comments':facade.comments,'pr_reviews':runtime.pr_reviews.detail(actor,job['id'])}
    (directory/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'result_path':str((directory/'result.json').resolve()),'job_status':job['status'],'phase':run['phase'] if run else None,
                      'test_status':run['test_status'] if run else None,'checks':len(run['checks']) if run else 0,'pr_recorded':len(facade.prs),'revision_comments':len(facade.comments)},ensure_ascii=True),flush=True)
    return 0 if job['status']=='completed' and run and run['test_status']=='passed' and len(facade.prs)==1 and result['source_unchanged'] and (not args.review or len(facade.comments)==1) else 1


if __name__=='__main__':
    raise SystemExit(main())
