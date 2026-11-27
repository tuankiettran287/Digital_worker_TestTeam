import asyncio
import base64
from contextlib import asynccontextmanager
from email import message_from_bytes, policy
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from app.mail_transport import (MailConfig, MailDeliveryError, MailTransport, MailUnavailable,
                                MailUncertain, build_message)


SENDER = 'office@example.test'
RECIPIENT = 'lead@example.test'
MESSAGE_ID = '<dw-123@digital-worker.local>'


def config(tmp_path):
    token = tmp_path / 'oauth.json'
    token.write_text('fake provider fixture', encoding='utf-8')
    return MailConfig.from_env({'DW_MAIL_MODE': 'gmail_mcp', 'DW_MAIL_FROM': SENDER,
                                'DW_GMAIL_MCP_TOKEN_FILE': str(token),
                                'DW_GMAIL_MCP_LEDGER_DIR': str(tmp_path / 'ledger')})


def message():
    return build_message(SENDER, RECIPIENT, 'Cần phản hồi', 'Bằng chứng', MESSAGE_ID)


def response(payload, *, error=False):
    return SimpleNamespace(is_error=error, structured_content=payload)


class FakeClient:
    def __init__(self):
        self.steps = []
        self.tools = ['gmail_status', 'gmail_send_message', 'gmail_get_receipt']
        self.status = response({'ready': True, 'sender': SENDER, 'protocol': 'dw-gmail-send-v1'})
        self.result = response({'status': 'accepted', 'sender': SENDER, 'recipient': RECIPIENT,
                                'message_id': MESSAGE_ID, 'gmail_message_id': 'g123'})
        self.arguments = None

    @asynccontextmanager
    async def connect(self, *args):
        # In the real SDK an AnyIO task group can wrap errors raised in the body.
        try:
            yield self
        except Exception as exc:
            raise ExceptionGroup('child details must stay private', [exc])

    async def list_tools(self):
        self.steps.append('list_tools')
        return SimpleNamespace(tools=[SimpleNamespace(name=t) for t in self.tools], next_cursor=None)

    async def call_tool(self, name, arguments):
        self.steps.append(name)
        if name == 'gmail_status':
            return self.status
        self.arguments = arguments
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def setup(monkeypatch, tmp_path):
    cfg = config(tmp_path)
    from app import gmail_mcp_transport
    client = FakeClient()
    monkeypatch.setattr(gmail_mcp_transport, '_client', client.connect)
    return MailTransport(cfg), client


def test_child_is_fixed_and_receives_only_os_settings_and_provider_paths(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    from app.gmail_mcp_transport import _server_parameters
    for key in ('OPENAI_API_KEY', 'DW_GMAIL_APP_PASSWORD', 'DW_OPERATOR_TOKEN', 'PYTHONPATH', 'GMAIL_MCP_COMMAND'):
        monkeypatch.setenv(key, 'sensitive-marker')
    params = _server_parameters(cfg)
    assert params.command == sys.executable and params.args == ['-m', 'app.gmail_mcp_server']
    assert Path(params.cwd) == Path(__file__).resolve().parents[1]
    assert params.env['DW_GMAIL_MCP_TOKEN_FILE'] == str(cfg.mcp_token_file)
    assert params.env['DW_GMAIL_MCP_LEDGER_DIR'] == str(cfg.mcp_ledger_directory)
    assert params.env['DW_MAIL_FROM'] == SENDER
    assert 'sensitive-marker' not in params.env.values()
    assert str(cfg.mcp_token_file) not in repr(cfg)


def test_mcp_sends_original_mime_after_authoritative_callback(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    sent = transport.send(message(), RECIPIENT, before_data=lambda: client.steps.append('grant'))
    assert client.steps == ['list_tools', 'gmail_status', 'grant', 'gmail_send_message']
    assert sent == {'status': 'accepted', 'message_id': MESSAGE_ID, 'gmail_message_id': 'g123'}
    args = client.arguments
    assert set(args) == {'raw','sender','recipient','message_id'}
    assert (args['sender'], args['recipient'], args['message_id']) == (SENDER, RECIPIENT, MESSAGE_ID)
    wire = message_from_bytes(base64.urlsafe_b64decode(args['raw']), policy=policy.default)
    assert wire['To'] == RECIPIENT and wire.get_content().strip() == 'Bằng chứng'


@pytest.mark.parametrize('fault', ['wrong-sender','wrong-protocol','sender-unverified','extra-tool','missing-tool','error-response'])
def test_failed_preflight_cannot_reach_send_intent(tmp_path, monkeypatch, fault):
    transport, client = setup(monkeypatch, tmp_path)
    if fault == 'wrong-sender': client.status.structured_content['sender'] = 'other@example.test'
    if fault == 'wrong-protocol': client.status.structured_content['protocol'] = 'other'
    if fault == 'sender-unverified': client.status.structured_content['ready'] = False
    if fault == 'extra-tool': client.tools.append('unrelated_tool')
    if fault == 'missing-tool': client.tools.remove('gmail_status')
    if fault == 'error-response': client.status.is_error = True
    with pytest.raises(MailUnavailable):
        transport.send(message(), RECIPIENT, before_data=lambda: client.steps.append('grant'))
    assert 'grant' not in client.steps and 'gmail_send_message' not in client.steps


def test_revocation_escapes_task_group_without_sending(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    class Revoked(Exception): pass
    def revoke():
        raise Revoked('grant changed')
    with pytest.raises(Revoked):
        transport.send(message(), RECIPIENT, before_data=revoke)
    assert 'gmail_send_message' not in client.steps


def test_slow_membership_preflight_does_not_consume_mcp_io_deadline(tmp_path, monkeypatch):
    from dataclasses import replace
    import time
    transport, client = setup(monkeypatch, tmp_path)
    transport.config = replace(transport.config, timeout=1)
    original = client.call_tool
    async def yielding_call(name, arguments):
        if name == 'gmail_send_message':
            await asyncio.sleep(0.01)
        return await original(name, arguments)
    monkeypatch.setattr(client, 'call_tool', yielding_call)
    result = transport.send(message(), RECIPIENT, before_data=lambda: time.sleep(1.1))
    assert result['status'] == 'accepted'
    assert client.steps.count('gmail_send_message') == 1


def test_mcp_submission_timeout_remains_bounded_after_host_preflight(tmp_path, monkeypatch):
    from dataclasses import replace
    transport, client = setup(monkeypatch, tmp_path)
    transport.config = replace(transport.config, timeout=1)
    original = client.call_tool
    async def slow_send(name, arguments):
        if name == 'gmail_send_message':
            await asyncio.sleep(1.1)
        return await original(name, arguments)
    monkeypatch.setattr(client, 'call_tool', slow_send)
    with pytest.raises(MailUncertain):
        transport.send(message(), RECIPIENT, before_data=lambda: None)


@pytest.mark.parametrize('fault', ['timeout','eof','error-result','no-id','bad-id','wrong-recipient',
                                   'wrong-sender','wrong-message','draft','no-structure','uncertain'])
def test_lost_or_unbound_send_receipt_is_uncertain(tmp_path, monkeypatch, fault):
    transport, client = setup(monkeypatch, tmp_path)
    if fault == 'timeout': client.result = asyncio.TimeoutError('secret value')
    if fault == 'eof': client.result = EOFError('secret value')
    if fault == 'error-result': client.result.is_error = True
    if fault == 'no-id': client.result.structured_content.pop('gmail_message_id')
    if fault == 'bad-id': client.result.structured_content['gmail_message_id'] = 'bad\nvalue'
    if fault == 'wrong-recipient': client.result.structured_content['recipient'] = SENDER
    if fault == 'wrong-sender': client.result.structured_content['sender'] = RECIPIENT
    if fault == 'wrong-message': client.result.structured_content['message_id'] = '<other@example.test>'
    if fault in ('draft','uncertain'): client.result.structured_content['status'] = fault
    if fault == 'no-structure': client.result.structured_content = None
    with pytest.raises(MailUncertain) as error:
        transport.send(message(), RECIPIENT)
    assert 'secret value' not in str(error.value)


@pytest.mark.parametrize('retryable', [True,False])
def test_explicit_rejection_retains_retryability_only(tmp_path, monkeypatch, retryable):
    transport, client = setup(monkeypatch, tmp_path)
    client.result = response({'status':'rejected','retryable':retryable,'message':'secret value',
                              'message_id':str(message()['Message-ID'])})
    with pytest.raises(MailDeliveryError) as error:
        transport.send(message(), RECIPIENT)
    assert error.value.retryable is retryable and 'secret value' not in str(error.value)


def test_unavailable_provider_after_verified_preflight_is_known_no_send(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    client.result = response({'status':'unavailable','retryable':False,
                              'message_id':str(message()['Message-ID'])})
    with pytest.raises(MailUnavailable):
        transport.send(message(), RECIPIENT)


def test_absent_local_oauth_file_stops_before_startup(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    transport.config.mcp_token_file.unlink()
    with pytest.raises(MailUnavailable):
        transport.send(message(), RECIPIENT)
    assert client.steps == []


def test_receipt_lookup_calls_only_read_tool(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    receipt = transport.receipt(message(), RECIPIENT)
    assert client.steps == ['list_tools', 'gmail_get_receipt']
    assert receipt['gmail_message_id'] == 'g123'


def test_receipt_lookup_survives_removal_of_oauth_credentials(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    transport.config.mcp_token_file.unlink()
    assert transport.receipt(message(), RECIPIENT)['gmail_message_id'] == 'g123'
    assert client.steps == ['list_tools', 'gmail_get_receipt']


def test_mismatched_rejection_cannot_authorize_retry(tmp_path, monkeypatch):
    transport, client = setup(monkeypatch, tmp_path)
    client.result = response({'status':'rejected','retryable':True,'message_id':'<other@example.test>'})
    with pytest.raises(MailUncertain):
        transport.send(message(), RECIPIENT)


@pytest.mark.parametrize('status', ['rejected', 'unavailable'])
def test_unbound_negative_reply_cannot_authorize_resubmission(tmp_path, monkeypatch, status):
    transport, client = setup(monkeypatch, tmp_path)
    client.result = response({'status':status, 'retryable':True})
    with pytest.raises(MailUncertain):
        transport.send(message(), RECIPIENT)
