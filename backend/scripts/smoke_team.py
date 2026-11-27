"""Real Codex CLI, synthetic backlog, and a recording-only GitHub adapter.

Run from the project root with: .venv/Scripts/python.exe -m scripts.smoke_team
Never reads or writes a real GitHub repository.
"""

import json
import argparse
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.connectors import CodexRunner
from app.roles import WORKERS
from app.runtime import Runtime
from app.store import Store


class SyntheticBacklog:
    def __init__(self):
        self.values = []

    def issues(self, repo):
        return self.values


class RecordingWriter:
    def __init__(self):
        self.calls = []

    def publish_work(self, worker_id, **values):
        return self.record(worker_id,values)

    def publish_bug(self, **values):
        return self.record('DW-T02',values)

    def record(self, worker_id, values):
        values['before_write']()
        self.calls.append({'worker_id':worker_id,'number':values['number'],'target_kind':values['target_kind'],'target':values['target'],'operation_id':values['operation_id']})
        return {'url':values['expected_source']['url'],'body_applied':True,'assignee':values['target'],'operation_id':values['operation_id']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume',help='Resume an existing synthetic smoke directory under data/qa.')
    args=parser.parse_args()
    directory=Path(args.resume).resolve() if args.resume else Path('data/qa')/('team-codex-'+uuid4().hex[:10])
    if args.resume and (not directory.is_relative_to(Path('data/qa').resolve()) or not (directory/'smoke.sqlite3').is_file()):
        raise ValueError('Resume must name an existing smoke directory within data/qa.')
    directory.mkdir(parents=True,exist_ok=True)
    store=Store(directory/'smoke.sqlite3')
    actor={'id':'qa','roles':['owner','assigner','validator','technical'],'projects':['*']}
    framework='''Pilot synthetic project. Playwright with TypeScript. Use @playwright/test, page.getByTestId, APIRequestContext; no self-healing writes.
Fixture account qa.synthetic@example.test, empty cart. Product SKU PILOT-100 price100; valid code SAVE10 gives90.
baseURL is process.env.BASE_URL, credentials come from fixture, never embed secrets. Example test file tests/cart.spec.ts imports test,expect from @playwright/test.
UI test IDs product-PILOT-100, add-to-cart, cart, coupon, apply-coupon, total. Checkout is out of scope. Scripts are drafts, tests have not been executed by this DW.'''
    if args.resume:
        project=store.projects(actor)[0]
    else:
        store.add_user('qa','Synthetic Pilot Reviewer',['owner','assigner','validator','technical'],['*'],uuid4().hex)
        project=store.create_project(actor,{'name':'Synthetic Codex team smoke','repo':'synthetic/pilot','github_mode':'read_write','framework_notes':framework,'auto_sync':True,'automation':{'enabled':False}})
        for worker_id in WORKERS:
            store.commission(actor,project['id'],worker_id,{key:'qa' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    github,writer=SyntheticBacklog(),RecordingWriter()
    runtime=Runtime(store,runner=CodexRunner(timeout=180),github=github,writer=writer)
    previous_result=json.loads((directory/'result.json').read_text(encoding='utf-8')) if args.resume and (directory/'result.json').exists() else None
    if not args.resume:
        runtime.tick()
    stamp=datetime.now(timezone.utc).isoformat()
    for number,title,labels,body in [
        (1,'Persist valid cart discount across refresh',['feature'],'''Synthetic requirement REQ-CART-1. Persona registered shopper, staging pilot.
AC1: after adding PILOT-100 and applying valid SAVE10, total is90.
AC2: refreshing the page keeps the discount and total90.
AC3: removing the item empties the cart; the discount must not leak to another account.
AC4: invalid or expired code is rejected and total stays100 with a visible validation message.
Source acceptance criteria approved for design by synthetic PM. Data is synthetic, no live user. Design concrete cases and regression scope with requirement/AC mapping.'''),
        (2,'Automation test failure in cart discount persistence',['automation-failure'],'''Synthetic pilot evidence, no real CI execution by DW. Run sample-build-42, commit sample123, Chromium, staging.
Test tests/cart.spec.ts:42 cart keeps discount on refresh.
Playwright setup: new authenticated context per test, add PILOT-100, apply SAVE10; UI total90 and GET /cart total90 before refresh.
After reload GET /cart returns HTTP200 with {subtotal:100,discount:0,total:100}; UI total100.
Assertion expected90 received100 at line42. Same synthetic log in3 independent fresh contexts/builds41,42,43.
Requirement REQ-CART-1/AC2 explicitly requires90 after refresh. No locator/timeout error; server response itself contains lost discount.
Classify only from supplied evidence, cite this issue and line42, hand off for verification without claiming you reran tests.''')]:
        github.values.append({'number':number,'title':title,'labels':labels,'body':body,'url':f'https://github.com/synthetic/pilot/issues/{number}','created_at':stamp,'updated_at':stamp})
    github.values.append({'number':3,'title':'Automate approved cart persistence testcase','labels':['automation','dw:approved-testcase'],
                          'body':'''Synthetic testcase TC-CART-APPROVED-1 approved by synthetic Test Lead for automation in this pilot only.
Requirement REQ-CART-1/AC2: valid SAVE10 discount persists across refresh.
Preconditions: authenticated Playwright storageState fixture for qa.synthetic@example.test, cart empty. Fixture ensures SKU PILOT-100 price100 and active SAVE10.
Steps: goto /products; click testid product-PILOT-100 then add-to-cart; goto /cart; fill coupon SAVE10; click apply-coupon; expect total to have text90; page.reload; expect total90.
Expected: total90 before and after reload, no checkout. Cleanup closes fresh browser context; fixture resets cart on next setup.
Use existing framework notes and env.BASE_URL. Draft TypeScript test only, include verification command but do not run it. Do not invent fixture implementation.''',
                          'url':'https://github.com/synthetic/pilot/issues/3','created_at':stamp,'updated_at':stamp})
    runtime.next_sync.clear()
    started=time.monotonic()
    for index in range(22):
        runtime.tick()
        processed=runtime.process_one()
        jobs=store.jobs(actor,project['id'])
        print(json.dumps({'turn':index+1,'processed':processed,'completed':sorted({j['worker_id'] for j in jobs if j['status']=='completed'}),
                          'waiting':[(j['worker_id'],j['status']) for j in jobs if j['status'] not in ('completed','superseded')]},ensure_ascii=True),flush=True)
        completed={j['worker_id'] for j in jobs if j['status']=='completed'}
        if completed==set(WORKERS) or not processed or time.monotonic()-started>850:
            break
    runtime.tick()
    jobs=store.jobs(actor,project['id'])
    result={'real_codex':True,'real_github_writes':False,'completed_workers':sorted({j['worker_id'] for j in jobs if j['status']=='completed'}),
            'jobs':[{'id':j['id'],'worker_id':j['worker_id'],'status':j['status'],'task_kind':j['input'].get('task_kind'),'error':j['error']} for j in jobs],
            'recorded_effects':(previous_result.get('recorded_effects',[]) if previous_result else [])+writer.calls,
            'receipts':runtime.autonomy.team.receipts(actor)['items'],'seconds':round(time.monotonic()-started,1)+(previous_result.get('seconds',0) if previous_result else 0)}
    (directory/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'result_path':str((directory/'result.json').resolve()),'completed_workers':result['completed_workers'],'seconds':result['seconds']},ensure_ascii=True),flush=True)
    return 0 if set(result['completed_workers'])==set(WORKERS) else 1


if __name__=='__main__':
    raise SystemExit(main())
