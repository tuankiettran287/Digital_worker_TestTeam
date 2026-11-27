import pytest
from app.email_notifications import EmailNotifications
from app.mail_transport import MailConfig
from app.store import DomainError
from test_email_notifications import office
from test_gmail_mcp_transport import setup, response, RECIPIENT, SENDER


@pytest.fixture
def mcp_office(office, tmp_path, monkeypatch):
    store, actor, project, job, _, _ = office
    store.set_email(actor, 'pm', RECIPIENT)
    transport, client = setup(monkeypatch, tmp_path)
    mail = EmailNotifications(store, transport=transport, config=transport.config)
    return store, actor, mail, client


def test_missing_mcp_config_shows_requested_mode_and_waits(office,monkeypatch):
    store, actor, _, _, _, _ = office
    store.set_email(actor, 'pm', RECIPIENT)
    monkeypatch.setenv('DW_MAIL_MODE','gmail_mcp')
    monkeypatch.delenv('DW_MAIL_FROM',raising=False)
    monkeypatch.delenv('DW_GMAIL_MCP_TOKEN_FILE',raising=False)
    mail = EmailNotifications(store)
    mail.tick()
    status = mail.status(actor)
    assert status['requested_mode'] == 'gmail_mcp' and status['configuration_error']
    assert status['counts'] == {'waiting_configuration':1}
    assert status['items'][0]['attempts'] == 0


def test_definite_provider_unavailability_waits_even_after_intent(mcp_office):
    _, actor, mail, client = mcp_office
    mail.collect()
    message_id = '<dw-' + mail.status(actor)['items'][0]['id'] + '@digital-worker.local>'
    client.result = response({'status':'unavailable','retryable':False, 'message_id':message_id})
    mail.tick()
    assert mail.status(actor)['counts'] == {'waiting_configuration':1}


def test_confirm_with_read_only_receipt_uses_original_envelope_and_records_ack(mcp_office):
    store, actor, mail, client = mcp_office
    client.result = EOFError('lost response')
    mail.tick()
    item = mail.status(actor)['items'][0]
    assert item['state'] == 'uncertain'
    original = dict(client.arguments)
    store.set_email(actor, 'pm', 'new@example.test')
    client.result = response({'status':'accepted','sender':SENDER,'recipient':RECIPIENT,
                              'message_id':original['message_id'],'gmail_message_id':'g-22'})
    mail.reconcile(actor, item['id'], 'Đã đối chiếu với sổ gửi Gmail')
    assert client.arguments == original and client.steps.count('gmail_send_message') == 1
    assert client.steps[-1] == 'gmail_get_receipt'
    row = mail.status(actor)['items'][0]
    assert (row['state'], row['gmail_message_id']) == ('accepted','g-22')
    with store.transaction() as db:
        assert db.execute("SELECT actor FROM audit WHERE action='mail_reconciled'").fetchone()[0] == 'pm'


def test_unconfirmed_or_unauthorized_receipt_leaves_uncertain(mcp_office):
    _, actor, mail, client = mcp_office
    client.result = EOFError()
    mail.tick()
    item = mail.status(actor)['items'][0]
    with pytest.raises(DomainError) as error:
        mail.reconcile({'id':'stranger','roles':['validator'],'projects':['*']},item['id'],'Check')
    assert error.value.status == 403 and 'gmail_get_receipt' not in client.steps
    client.result = response({'status':'accepted','sender':SENDER,'recipient':RECIPIENT,
                              'message_id':'<other@digital-worker.local>','gmail_message_id':'other'})
    with pytest.raises(DomainError):
        mail.reconcile(actor, item['id'], 'Check')
    assert mail.status(actor)['counts'] == {'uncertain':1}


def test_uncertain_manual_retry_keeps_original_provider_ledger(mcp_office,tmp_path):
    _, actor, mail, client = mcp_office
    client.result = EOFError()
    mail.tick()
    item = mail.status(actor)['items'][0]
    mail.retry(actor,item['id'],'Đã kiểm tra',confirmed_not_sent=True)
    mail.config=MailConfig(mode='spool',sender=SENDER,spool_directory=tmp_path/'other')
    mail.tick()
    assert mail.status(actor)['counts'] == {'waiting_configuration':1}
    assert client.steps.count('gmail_send_message')==1
