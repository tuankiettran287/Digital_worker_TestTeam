"""Actual MCP SDK stdio, all seven DW identities and durable provider deduplication."""
import json
from pathlib import Path
import sys

import pytest
from mcp import StdioServerParameters

from app.email_notifications import EmailNotifications
from app.mail_transport import MailConfig, MailTransport, MailUncertain, build_message
from app.roles import WORKERS
from app.runtime import Runtime
from app.store import Store


ROOT = Path(__file__).resolve().parents[1]


def fixture_transport(monkeypatch, directory, outcome='accepted'):
    from app import gmail_mcp_transport
    from app.connectors import GitHubClient
    monkeypatch.setattr(GitHubClient,'is_collaborator',lambda self,repo,login:True)
    directory.mkdir(exist_ok=True)
    (directory / 'fake.token.json').write_text('{}', encoding='utf-8')
    config = MailConfig.from_env({'DW_MAIL_MODE': 'gmail_mcp',
        'DW_MAIL_FROM': 'dw-synthetic@example.test',
        'DW_GMAIL_MCP_TOKEN_FILE': str(directory / 'fake.token.json'),
        'DW_GMAIL_MCP_LEDGER_DIR': str(directory / 'ledger'),
        'DW_MAIL_TIMEOUT_SECONDS': '20'})
    original = gmail_mcp_transport._server_parameters

    def parameters(cfg):
        production = original(cfg)
        return StdioServerParameters(command=sys.executable, cwd=ROOT, env=production.env,
            args=[str(ROOT / 'tests/support/gmail_mcp_stdio.py'), '--directory', str(directory),
                  '--outcome', outcome])

    monkeypatch.setattr(gmail_mcp_transport, '_server_parameters', parameters)
    return config


def calls(directory):
    path = directory / 'provider-calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


@pytest.mark.parametrize('member', [True, False])
def test_all_seven_dw_send_via_real_stdio_without_ui(monkeypatch, tmp_path, member):
    config = fixture_transport(monkeypatch, tmp_path)
    store = Store(tmp_path / 'office.sqlite3')
    store.add_user('pm', 'Synthetic PM', ['owner','assigner','validator','technical'], ['*'], 'synthetic-token')
    actor = store.authenticate('synthetic-token')
    store.set_github_login(actor, 'pm', 'github-pm')
    project = store.create_project(actor, {'name': 'MCP offline team', 'repo': 'synthetic/project', 'auto_sync': False})
    Runtime(store)
    for worker_id in WORKERS:
        store.commission(actor, project['id'], worker_id, {key: 'pm' for key in
            ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
        job = store.enqueue(project['id'], worker_id, 'Cần dữ kiện: ' + worker_id,
            {'body':'Synthetic missing acceptance criteria'}, 'manual', 'mcp-' + worker_id,
            'v1', '', 'pm')
        claim = store.claim()
        assert claim['id'] == job['id']
        store.finish(job['id'], claim['claim_token'], {'summary': 'Cần AC để tiếp tục',
            'markdown':'Synthetic: cung cấp AC-1.', 'missing_information':['AC-1'], 'evidence':[]})
    mail = EmailNotifications(store, config=config)
    mail.tick()
    assert mail.status(actor)['counts'] == {'waiting_address': 7}
    assert not calls(tmp_path)
    store.set_email(actor, 'pm', 'assigned-synthetic@example.test')
    from app.connectors import GitHubClient
    monkeypatch.setattr(GitHubClient,'is_collaborator',lambda self,repo,login:member)
    mail.tick()
    state = mail.status(actor)
    if not member:
        assert state['counts'] == {'waiting_membership': 7}, state
        assert not calls(tmp_path)
        EmailNotifications(store, config=config).tick()
        assert not calls(tmp_path)
        return
    assert state['counts'] == {'accepted': 7}, state
    assert len(calls(tmp_path)) == 7
    assert all(item['gmail_message_id'] for item in state['items'])
    EmailNotifications(store, config=config).tick()
    assert len(calls(tmp_path)) == 7


def test_accepted_replay_returns_same_provider_receipt(monkeypatch, tmp_path):
    config = fixture_transport(monkeypatch, tmp_path)
    message = build_message(config.sender, 'assigned-synthetic@example.test',
        'Synthetic replay', 'Synthetic body', '<dw-mcp-replay@digital-worker.local>')
    first = MailTransport(config).send(message, 'assigned-synthetic@example.test')
    second = MailTransport(config).send(message, 'assigned-synthetic@example.test')
    assert first['status'] == second['status'] == 'accepted'
    assert first['gmail_message_id'] == second['gmail_message_id']
    assert len(calls(tmp_path)) == 1


def test_uncertain_provider_never_repeats_post(monkeypatch, tmp_path):
    config = fixture_transport(monkeypatch, tmp_path, 'uncertain')
    message = build_message(config.sender, 'assigned-synthetic@example.test',
        'Synthetic lost reply', 'Synthetic body', '<dw-mcp-unknown@digital-worker.local>')
    for _ in range(2):
        with pytest.raises(MailUncertain):
            MailTransport(config).send(message, 'assigned-synthetic@example.test')
    assert len(calls(tmp_path)) == 1


def test_confirmed_provider_receipt_reconciles_outbox_without_resend(monkeypatch, tmp_path):
    from app.gmail_mcp_server import GmailSendService
    config = fixture_transport(monkeypatch, tmp_path, 'uncertain')
    store = Store(tmp_path / 'office.sqlite3')
    store.add_user('pm', 'Synthetic PM', ['owner','assigner','validator','technical'], ['*'], 'synthetic-token')
    actor = store.authenticate('synthetic-token')
    store.set_github_login(actor, 'pm', 'github-pm')
    store.set_email(actor, 'pm', 'assigned-synthetic@example.test')
    project = store.create_project(actor, {'name': 'MCP reconcile', 'repo': 'synthetic/project', 'auto_sync': False})
    Runtime(store)
    store.commission(actor, project['id'], 'DW-T01', {key: 'pm' for key in
        ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    job = store.enqueue(project['id'], 'DW-T01', 'Need AC', {'body':'Synthetic'},
                        'manual', 'reconcile', 'v1', '', 'pm')
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary': 'Need AC', 'markdown':'Synthetic AC',
                 'missing_information':['AC-1'], 'evidence':[]})
    mail = EmailNotifications(store, config=config)
    mail.tick()
    item = mail.status(actor)['items'][0]
    assert item['state'] == 'uncertain'
    assert len(calls(tmp_path)) == 1
    service = GmailSendService(config.sender, config.mcp_token_file, config.mcp_ledger_directory)
    service.resolve('<dw-' + item['id'] + '@digital-worker.local>',
                    'Synthetic admin found matching provider record', gmail_message_id='recovered-synthetic-id')
    mail.reconcile(actor, item['id'], 'Synthetic provider receipt was checked')
    item = mail.status(actor)['items'][0]
    assert item['state'] == 'accepted'
    assert item['gmail_message_id'] == 'recovered-synthetic-id'
    mail.tick()
    assert len(calls(tmp_path)) == 1


def test_operator_mail_reconcile_routes_to_read_only_operation(monkeypatch):
    from types import SimpleNamespace
    from app import worker_cli
    observed = []

    class Notifications:
        def reconcile(self, actor, message_id, note):
            observed.append((actor['id'], message_id, note))

        def status(self, actor):
            return {'mode':'gmail_mcp', 'counts':{'accepted':1}}

    monkeypatch.setattr(worker_cli, 'Runtime', lambda store: SimpleNamespace(notifications=Notifications()))
    args = worker_cli.build_parser().parse_args(['--actor','admin','mail','reconcile',
                                               '--id','synthetic-mail','--note','Provider checked'])
    result = worker_cli.operate(None, {'id':'admin'}, args)
    assert observed == [('admin', 'synthetic-mail', 'Provider checked')]
    assert result['counts'] == {'accepted':1}


def test_corrected_email_after_definite_no_send_reaches_new_assignee_address(monkeypatch, tmp_path):
    import base64
    config = fixture_transport(monkeypatch, tmp_path, 'reject_once')
    store = Store(tmp_path / 'office.sqlite3')
    store.add_user('pm', 'Synthetic PM', ['owner','assigner','validator','technical'], ['*'], 'synthetic-token')
    actor = store.authenticate('synthetic-token')
    store.set_github_login(actor, 'pm', 'github-pm')
    store.set_email(actor, 'pm', 'old-synthetic@example.test')
    project = store.create_project(actor, {'name': 'MCP correction', 'repo': 'synthetic/project', 'auto_sync': False})
    Runtime(store)
    store.commission(actor, project['id'], 'DW-T01', {key: 'pm' for key in
        ('business_owner','work_assigner','validator','backup_validator','technical_owner')})
    job = store.enqueue(project['id'], 'DW-T01', 'Need AC', {'body':'Synthetic'},
                        'manual', 'email-correction', 'v1', '', 'pm')
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary': 'Need AC', 'markdown':'Synthetic AC',
                 'missing_information':['AC-1'], 'evidence':[]})
    mail = EmailNotifications(store, config=config)
    mail.tick()
    assert mail.status(actor)['counts'] == {'queued':1}
    store.set_email(actor, 'pm', 'corrected-synthetic@example.test')
    with store.transaction() as database:
        database.execute('UPDATE email_outbox SET next_attempt=NULL')
    mail.tick()
    assert mail.status(actor)['counts'] == {'accepted':1}
    assert len(calls(tmp_path)) == 2
    wire = base64.urlsafe_b64decode(calls(tmp_path)[-1]['raw'])
    assert b'To: corrected-synthetic@example.test' in wire
