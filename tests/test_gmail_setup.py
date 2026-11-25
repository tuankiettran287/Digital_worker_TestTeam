import base64
import json
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests


def test_check_without_configuration_is_safe_and_pending(monkeypatch, capsys):
    from app import gmail_setup

    monkeypatch.setattr(gmail_setup, 'load_environment', lambda: None)
    for key in ('DW_MAIL_FROM', 'DW_GMAIL_MCP_TOKEN_FILE', 'DW_GMAIL_MCP_LEDGER_DIR'):
        monkeypatch.delenv(key, raising=False)
    assert gmail_setup.main(['check']) != 0
    assert json.loads(capsys.readouterr().out)['ready'] is False


def test_authorize_rejects_non_google_endpoint_before_starting_loopback(tmp_path, monkeypatch, capsys):
    from app import gmail_setup

    monkeypatch.setattr(gmail_setup, 'load_environment', lambda: None)
    config = tmp_path/'client.json'
    config.write_text(json.dumps({'installed': {'client_id':'desktop.apps.googleusercontent.com',
        'client_secret':'synthetic-private-client', 'token_uri':'https://misconfigured.invalid/token',
        'auth_uri': 'https://accounts.google.com/o/oauth2/auth'}}), encoding='utf-8')
    monkeypatch.setattr(gmail_setup, 'installed_flow', lambda *args: pytest.fail('Unexpected OAuth flow'))
    token = tmp_path/'token.json'
    assert gmail_setup.main(['authorize','--client-file',str(config),'--token-file',str(token)]) != 0
    assert not token.exists()
    assert 'synthetic-private-client' not in capsys.readouterr().out


def test_authorize_saves_offline_credential_for_verified_account(tmp_path, monkeypatch, capsys):
    from app import gmail_setup

    monkeypatch.setattr(gmail_setup, 'load_environment', lambda: None)
    config = tmp_path/'client.json'
    config.write_text(json.dumps({'installed': {'client_id':'desktop.apps.googleusercontent.com',
        'client_secret':'synthetic-private-client', 'token_uri':'https://oauth2.googleapis.com/token',
        'auth_uri':'https://accounts.google.com/o/oauth2/auth'}}), encoding='utf-8')

    def loopback(**options):
        assert options['host'] == '127.0.0.1'
        assert options['port'] == 0
        return SimpleNamespace(refresh_token='synthetic-private-refresh', token='synthetic-private-access',
                               granted_scopes=gmail_setup.SCOPES)

    monkeypatch.setattr(gmail_setup, 'installed_flow', lambda config, timeout:
                        SimpleNamespace(run_local_server=loopback))
    monkeypatch.setattr(gmail_setup, 'google_identity',
                        lambda client, token: ('sender@example.test', 'subject-one'))
    token = tmp_path/'token.json'
    args = ['authorize','--client-file',str(config),'--token-file',str(token),'--sender','sender@example.test']
    assert gmail_setup.main(args) == 0
    output = capsys.readouterr()
    assert 'synthetic-private-' not in output.out + output.err
    saved = json.loads(token.read_text(encoding='utf-8'))
    assert saved['sender'] == 'sender@example.test'
    assert saved['subject'] == 'subject-one'
    assert saved['refresh_token'] == 'synthetic-private-refresh'
    assert 'access_token' not in saved


def test_real_oauth_client_uses_pkce_and_disallows_token_endpoint_redirects(monkeypatch):
    from app import gmail_setup

    config = {'installed': {'client_id': 'desktop.apps.googleusercontent.com',
        'client_secret': 'synthetic-private-client', 'token_uri': 'https://oauth2.googleapis.com/token',
        'auth_uri': 'https://accounts.google.com/o/oauth2/auth'}}
    flow = gmail_setup.installed_flow(config, 20)
    flow.redirect_uri = 'http://127.0.0.1:48150/'
    url, state = flow.authorization_url()
    query = parse_qs(urlsplit(url).query)
    assert query['code_challenge_method'] == ['S256']
    assert query['access_type'] == ['offline']
    requested = {'openid', 'https://www.googleapis.com/auth/userinfo.email',
                 'https://www.googleapis.com/auth/gmail.send'}
    assert set(query['scope'][0].split()) == requested

    def exchange(session, *args, **options):
        assert args[1] == 'https://oauth2.googleapis.com/token'
        assert options['allow_redirects'] is False
        assert options['timeout'] == 20
        assert options['data']['code_verifier'] == flow.code_verifier
        assert options['data']['client_secret'] == 'synthetic-private-client'
        assert options['data']['client_id'] == 'desktop.apps.googleusercontent.com'
        response = requests.Response()
        response.status_code = 200
        response.request = requests.Request('POST', args[1]).prepare()
        response._content = json.dumps({'access_token': 'access-test', 'refresh_token': 'offline-test',
            'token_type': 'Bearer', 'scope': ' '.join(sorted(requested)), 'expires_in': 3600}).encode()
        return response

    monkeypatch.setattr(requests.Session, 'request', exchange)
    flow.fetch_token(authorization_response=f'https://127.0.0.1:48150/?code=fake-code&state={state}')
    assert flow.credentials.refresh_token == 'offline-test'


@pytest.mark.parametrize('decision, disposition, state', [
    (['--confirmed-not-sent'], 'not_sent', 'retry_allowed'),
    (['--gmail-message-id', 'reconciled-gmail-id'], 'accepted', 'accepted'),
])
def test_resolve_updates_ledger_offline_and_scrubs_note(tmp_path, monkeypatch, capsys, decision, disposition, state):
    from app import gmail_setup
    from app.gmail_mcp_server import GmailSendService
    from app.mail_transport import MailUncertain, build_message

    sender, recipient = 'sender@example.test', 'recipient@example.test'
    message_id = '<dw-reconcile@digital-worker.local>'
    raw = base64.urlsafe_b64encode(build_message(sender, recipient, 'Subject', 'Body', message_id).as_bytes())
    token = tmp_path/'offline-token.json'
    ledger = tmp_path/'gmail-mcp-ledger'

    def interrupt(raw):
        raise MailUncertain('Response lost')

    provider = SimpleNamespace(status=lambda: {'ready': True, 'sender': sender}, send=interrupt)
    service = GmailSendService(sender, token, ledger, provider=provider)
    assert service.send(raw.decode('ascii'), sender, recipient, message_id)['status'] == 'uncertain'
    monkeypatch.setattr(gmail_setup, 'load_environment', lambda: None)
    monkeypatch.setenv('DW_MAIL_FROM', sender)
    monkeypatch.setenv('DW_GMAIL_MCP_TOKEN_FILE', str(token))
    monkeypatch.setenv('DW_GMAIL_MCP_LEDGER_DIR', str(ledger))
    assert gmail_setup.main(['resolve','--message-id', message_id, '--note', 'Reviewed password=canary', *decision]) == 0
    assert json.loads(capsys.readouterr().out)['disposition'] == disposition
    with sqlite3.connect(next(ledger.glob('*.sqlite3'))) as db:
        assert db.execute('SELECT state FROM gmail_sends').fetchone()[0] == state
        assert db.execute('SELECT note FROM gmail_send_resolutions').fetchone()[0] == 'Reviewed password=[redacted]'
