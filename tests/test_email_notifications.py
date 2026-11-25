import pytest
from app.runtime import Runtime
from app.store import Store,DomainError
from app.email_notifications import EmailNotifications
from app.mail_transport import MailConfig,MailUncertain


class Offline:
    def issues(self,repo): return []


class Transport:
    def __init__(self): self.sent=[]; self.uncertain=False; self.before=None
    def send(self,message,recipient,*,before_data=None):
        if self.before: self.before()
        before_data()
        self.sent.append((message,recipient))
        if self.uncertain: raise MailUncertain('unknown')
        return {'status':'accepted','message_id':str(message['Message-ID'])}


@pytest.fixture
def office(tmp_path,monkeypatch):
    from app.connectors import GitHubClient
    monkeypatch.setattr(GitHubClient,'is_collaborator',lambda self,repo,login:True)
    store=Store(tmp_path/'state.sqlite3')
    store.add_user('pm','PM',['owner','assigner','validator','technical'],['*'],'token')
    actor=store.authenticate('token')
    store.set_github_login(actor,'pm','github-pm')
    project=store.create_project(actor,{'name':'Mail pilot','repo':'org/repo','auto_sync':True})
    store.commission(actor,project['id'],'DW-T01',{key:'pm' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    Runtime(store,github=Offline())
    job=store.enqueue(project['id'],'DW-T01','Need AC',{'body':'AC missing'},'manual','ac','1','https://github.com/org/repo/issues/1','pm')
    claim=store.claim()
    store.finish(job['id'],claim['claim_token'],{'summary':'Cần AC','markdown':'password=private-value','missing_information':['AC-1'],'evidence':[]})
    cfg=MailConfig(mode='gmail',sender='dw@gmail.com',username='dw@gmail.com',password='test-only')
    transport=Transport()
    mail=EmailNotifications(store,transport=transport,config=cfg)
    return store,actor,project,job,mail,transport


def test_unconfigured_recipient_waits_then_sends_once(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'].get('waiting_address')==1
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick(); mail.tick()
    assert len(transport.sent)==1
    message,address=transport.sent[0]
    assert address=='assigned@example.test'
    assert 'private-value' not in message.get_content()
    assert 'AC-1' in message.get_content()
    assert '/api/' not in message.get_content()
    assert mail.status(actor)['counts']['accepted']==1


def test_disabled_mail_is_not_sent_and_restart_deduplicates(office):
    store,actor,project,job,mail,transport=office
    store.set_email(actor,'pm','assigned@example.test')
    mail.config=MailConfig()
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'].get('waiting_configuration')==1
    other=EmailNotifications(store,transport=transport,config=MailConfig(mode='gmail',sender='dw@gmail.com'))
    other.tick(); other.tick()
    assert len(transport.sent)==1


def test_uncertain_mail_never_auto_resends(office):
    store,actor,project,job,mail,transport=office
    store.set_email(actor,'pm','assigned@example.test')
    transport.uncertain=True
    mail.tick(); mail.tick()
    item=mail.status(actor)['items'][0]
    assert item['state']=='uncertain' and len(transport.sent)==1
    with pytest.raises(DomainError): mail.retry(actor,item['id'],'Retry')
    mail.retry(actor,item['id'],'Provider confirms not sent',confirmed_not_sent=True)
    transport.uncertain=False
    mail.tick()
    assert len(transport.sent)==2
    assert transport.sent[0][0]['Message-ID']==transport.sent[1][0]['Message-ID']


def test_changed_email_during_preflight_blocks_old_recipient(office):
    store,actor,project,job,mail,transport=office
    store.set_email(actor,'pm','old@example.test')
    transport.before=lambda:store.set_email(actor,'pm','new@example.test')
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['items'][0]['state']=='queued'
    transport.before=None
    mail.tick()
    assert transport.sent[0][1]=='new@example.test'


def test_cancelled_or_reassigned_work_does_not_send_old_mail(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    store.set_email(actor,'pm','assigned@example.test')
    with store.transaction() as db: db.execute("UPDATE jobs SET status='superseded' WHERE id=?",(job['id'],))
    mail.tick()
    assert not transport.sent


def test_status_and_retry_are_project_scoped(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    outsider={'id':'other','roles':['owner'],'projects':['other-project']}
    assert mail.status(outsider)['items']==[]
    with pytest.raises(DomainError): mail.retry(outsider,mail.status(actor)['items'][0]['id'],'retry')


def test_waiting_addresses_do_not_starve_later_ready_mail(office):
    store,actor,project,job,mail,transport=office
    for index in range(20):
        person='p'+str(index)
        store.add_user(person,person,['validator'],['*'],'token-'+person)
        store.set_github_login(actor,person,'github-'+person)
        if index==19: store.set_email(actor,person,'ready@example.test')
        work=store.enqueue(project['id'],'DW-T01','Need AC',{'body':'AC missing'},'manual',person,'1','','pm')
        with store.transaction() as db: db.execute('UPDATE jobs SET validator=? WHERE id=?',(person,work['id']))
        claim=store.claim()
        store.finish(work['id'],claim['claim_token'],{'summary':'Need AC','markdown':'AC','missing_information':['AC'],'evidence':[]})
    mail.tick(); mail.tick()
    assert any(address=='ready@example.test' for _,address in transport.sent)


def test_stale_delivery_cannot_take_or_cancel_new_claim(office):
    store,actor,project,job,mail,transport=office
    store.set_email(actor,'pm','assigned@example.test')
    def replace_claim():
        with store.transaction() as db:
            db.execute("UPDATE email_outbox SET claim_token='replacement-owner',state='claimed'")
    transport.before=replace_claim
    mail.tick()
    assert not transport.sent
    with store.transaction() as db:
        row=db.execute('SELECT state,claim_token FROM email_outbox').fetchone()
        assert tuple(row)==('claimed','replacement-owner')


def test_reassigned_validator_receives_pending_mail(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    store.add_user('new','New validator',['validator'],['*'],'new-token')
    store.set_github_login(actor,'new','github-new')
    store.set_email(actor,'new','new@example.test')
    with store.transaction() as db: db.execute("UPDATE jobs SET validator='new' WHERE id=?",(job['id'],))
    mail.tick(); mail.tick()
    assert len(transport.sent)==1 and transport.sent[0][1]=='new@example.test'


def test_completed_case_does_not_send_old_verification_request(office):
    store,actor,project,job,mail,transport=office
    runtime=Runtime(store,github=Offline())
    with store.transaction() as db: db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
    runtime.cases.reconcile()
    case=runtime.cases.list(actor)[0]
    runtime.cases.verify(actor,case['id'],'Đã xác minh',['AC-1 approved'])
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick()
    assert len(transport.sent)==1
    assert 'case_verified' in transport.sent[0][0].get_content()


def test_retry_keeps_administrator_reconciliation_note(office):
    store,actor,project,job,mail,transport=office
    store.set_email(actor,'pm','assigned@example.test')
    transport.uncertain=True
    mail.tick()
    item=mail.status(actor)['items'][0]
    mail.retry(actor,item['id'],'Provider confirmed absent',confirmed_not_sent=True)
    with store.transaction() as db:
        event=db.execute("SELECT detail FROM audit WHERE action='mail_retry_authorized'").fetchone()
    assert event and 'Provider confirmed absent' in event['detail']


def test_assignee_return_can_receive_previously_cancelled_unsent_request(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    store.add_user('new','New',['validator'],['*'],'new-token')
    with store.transaction() as db: db.execute("UPDATE jobs SET validator='new' WHERE id=?",(job['id'],))
    mail.tick()
    with store.transaction() as db: db.execute("UPDATE jobs SET validator='pm' WHERE id=?",(job['id'],))
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick(); mail.tick()
    assert len(transport.sent)==1 and transport.sent[0][1]=='assigned@example.test'


def test_unread_receipt_mail_has_action_id_and_no_dashboard_dependency(office):
    store,actor,project,job,mail,transport=office
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
        db.execute("INSERT INTO handoffs(id,project_id,from_job_id,target_kind,target,status,reason,outcome,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                   ('receipt1',project['id'],job['id'],'person','pm','received','Please review','ready','2026-11-25T00:00:00Z'))
        store.audit(db,project['id'],job['id'],'DW-T01','handoff_received',{'receipt_id':'receipt1','target':'pm','target_kind':'person'})
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick()
    assert len(transport.sent)==1
    text=transport.sent[0][0].get_content()
    assert 'receipt --id receipt1 --action accept' in text
    assert 'localhost' not in text and '127.0.0.1' not in text


def test_draft_email_is_bound_to_exact_artifact_version(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    store.retry(actor,job['id'],'New facts')
    claim=store.claim()
    store.finish(job['id'],claim['claim_token'],{'summary':'Need second fact','markdown':'version2',
                 'missing_information':['AC-2'],'evidence':[]})
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick()
    assert len(transport.sent)==1
    assert 'AC-2' in transport.sent[0][0].get_content()
    assert 'AC-1' not in transport.sent[0][0].get_content()


def test_revoked_project_scope_cannot_requeue_and_starve_others(office):
    import json
    store,actor,project,job,mail,transport=office
    mail.tick()
    with store.transaction() as db: db.execute('UPDATE users SET projects=? WHERE id=?',(json.dumps(['other']),'pm'))
    mail.tick(); mail.tick()
    assert mail.status()['counts'].get('cancelled')==1
    assert mail.status()['counts'].get('queued',0)==0


def test_recovered_discovery_alert_is_not_delivered_later(office):
    store,actor,project,job,mail,transport=office
    # Retire the fixture's missing-information request.
    with store.transaction() as db: db.execute("UPDATE jobs SET status='superseded' WHERE id=?",(job['id'],))
    store.record_sync(project['id'],'Cannot reach GitHub')
    mail.tick()
    store.record_sync(project['id'])
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick()
    assert not transport.sent


def test_ui_sample_jobs_never_trigger_live_notifications(office):
    store,actor,project,job,mail,transport=office
    mail.tick()
    with store.transaction() as db: db.execute("UPDATE jobs SET source_kind='sample' WHERE id=?",(job['id'],))
    store.set_email(actor,'pm','assigned@example.test')
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'].get('cancelled')==1
