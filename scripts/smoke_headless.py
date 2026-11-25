"""Real Codex P01 report, automatic headless duty and local MIME spool only."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from app.connectors import CodexRunner
from app.email_notifications import EmailNotifications
from app.mail_transport import MailConfig,MailTransport
from app.runtime import Runtime
from app.service import run_once
from app.store import Store


class OfflineGitHub:
    def issues(self,repo): return []


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',required=True)
    args=parser.parse_args()
    directory=Path(args.directory).resolve(); directory.mkdir(parents=True,exist_ok=False)
    store=Store(directory/'digital-worker.sqlite3')
    token=uuid4().hex
    store.add_user('qa','Synthetic PM',['owner','assigner','validator','technical'],['*'],token)
    actor=store.authenticate(token)
    store.set_email(actor,'qa','assigned@example.test')
    (directory/'operator-token.txt').write_text(token,encoding='utf-8')
    project=store.create_project(actor,{'name':'Synthetic headless team','repo':'synthetic/pilot','auto_sync':True,'automation':{'enabled':False}})
    for worker in ('DW-T01','DW-P01'):
        store.commission(actor,project['id'],worker,{key:'qa' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    runtime=Runtime(store,runner=CodexRunner(timeout=180),github=OfflineGitHub())
    root=store.enqueue(project['id'],'DW-T01','Synthetic TC-CART-1 design',{'body':'REQ-CART-1 discount remains90 after reload.'},'manual','cart-design','v1','','qa')
    claim=store.claim()
    store.finish(root['id'],claim['claim_token'],{'summary':'Synthetic TC ready','markdown':'TC-CART-1 maps REQ-CART-1. Expected90 after reload. This is design, no run occurred.',
                 'missing_information':[],'evidence':['REQ-CART-1','TC-CART-1']})
    artifact=store.detail(actor,root['id'])['artifacts'][0]
    store.review(actor,root['id'],artifact['id'],'approve','Synthetic reviewer checked design',0)
    store.complete(actor,root['id'],'Design handed off; product outcome not verified',0)
    cfg=MailConfig(mode='spool',sender='dw-pilot@example.test',spool_directory=directory/'mail-spool')
    runtime.notifications=EmailNotifications(store,config=cfg,transport=MailTransport(cfg))
    print('Running automatic P01 duty with real Codex; all GitHub and email effects are offline.',flush=True)
    result=run_once(runtime)
    p01=next(j for j in store.jobs(actor,project['id']) if j['worker_id']=='DW-P01')
    if p01['status']!='completed':
        raise RuntimeError('P01 did not complete the report handoff: '+p01['status']+' '+p01['error'])
    cases=runtime.cases.list(actor)
    assert len(cases)==1 and cases[0]['state']=='awaiting_verification'
    counts=runtime.notifications.status(actor)['counts']
    assert counts.get('spooled',0)>=2 and counts.get('accepted',0)==0
    files=list((directory/'mail-spool').glob('*.eml'))
    assert any(b'receipt --id' in path.read_bytes() for path in files)
    runtime.notifications.tick()
    assert len(list((directory/'mail-spool').glob('*.eml')))==len(files)
    evidence={'real_codex':True,'http_server_started':False,'real_github_writes':False,'real_email_sent':False,
              'p01_status':p01['status'],'case_state':cases[0]['state'],'spooled_messages':len(files),
              'recipient_source':'configured user account','email_states':counts,
              'p01_artifact':store.detail(actor,p01['id'])['artifacts'][-1]['result'],'project_id':project['id']}
    (directory/'result.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'result':str(directory/'result.json'),'spooled_messages':len(files),'case_state':cases[0]['state']}),flush=True)


if __name__=='__main__': main()
