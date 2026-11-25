import asyncio
import base64
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.gmail_mcp_server import GmailSendService, create_server
from app.mail_transport import MailDeliveryError, MailUnavailable, MailUncertain, build_message


SENDER = 'sender@gmail.com'
RECIPIENT = 'reviewer@example.test'
MESSAGE_ID = '<dw-test@digital-worker.local>'
BODY = 'Kiểm tra bằng chứng trước khi xác nhận.'


def encode(message):
    return base64.urlsafe_b64encode(message).decode('ascii')


def wire_message(body=BODY):
    return build_message(SENDER, RECIPIENT, 'DW yêu cầu phản hồi', body, MESSAGE_ID).as_bytes()


def request(raw=None, **overrides):
    return {
        'raw': raw if raw is not None else encode(wire_message()),
        'sender': SENDER,
        'recipient': RECIPIENT,
        'message_id': MESSAGE_ID,
        **overrides,
    }


class FakeProvider:
    def __init__(self, *, sender=SENDER, outcome=None):
        self.sender = sender
        self.outcome = outcome
        self.calls = []

    def status(self):
        if isinstance(self.sender, Exception):
            raise self.sender
        return {'ready': True, 'sender': self.sender}

    def send(self, raw):
        self.calls.append(raw)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        if self.outcome is not None:
            return self.outcome
        return {'id': 'provider-123', 'threadId': 'thread-456'}


def service(tmp_path, provider):
    return GmailSendService(SENDER, tmp_path / 'token.json', tmp_path / 'ledger', provider=provider)


def expected_receipt(gmail_message_id='provider-123', **metadata):
    return {
        'status': 'accepted',
        'sender': SENDER,
        'recipient': RECIPIENT,
        'message_id': MESSAGE_ID,
        'gmail_message_id': gmail_message_id,
        **metadata,
    }


def test_server_registers_only_the_send_status_and_receipt_tools(tmp_path):
    server = create_server(service(tmp_path, FakeProvider()))
    listed = asyncio.run(server.list_tools())
    assert {tool.name for tool in listed} == {'gmail_status', 'gmail_send_message', 'gmail_get_receipt'}


def test_all_mcp_tools_return_their_fields_as_structured_content(tmp_path):
    server = create_server(service(tmp_path, FakeProvider()))
    status = asyncio.run(server.call_tool('gmail_status', {}))
    assert status.structured_content == {'ready': True, 'sender': SENDER, 'protocol': 'dw-gmail-send-v1'}
    sent = asyncio.run(server.call_tool('gmail_send_message', request()))
    assert sent.structured_content == expected_receipt(thread_id='thread-456')
    receipt = asyncio.run(server.call_tool('gmail_get_receipt', request()))
    assert receipt.structured_content == sent.structured_content


def test_status_is_bound_to_the_verified_sender(tmp_path):
    provider = FakeProvider()
    adapter = service(tmp_path, provider)
    assert adapter.status() == {'ready': True, 'sender': SENDER, 'protocol': 'dw-gmail-send-v1'}
    provider.sender = 'unexpected@gmail.com'
    assert adapter.status() == {'ready': False, 'sender': '', 'protocol': 'dw-gmail-send-v1'}
    assert adapter.send(**request())['status'] == 'unavailable'
    assert provider.calls == []


@pytest.mark.parametrize(
    'change',
    [
        {'sender': 'elsewhere@example.test'},
        {'recipient': 'alternate@example.test'},
        {'message_id': '<dw-other@digital-worker.local>'},
        {'message_id': MESSAGE_ID + '\r\nBcc: victim@example.test'},
        {'raw': '!not-base64url'},
        {'raw': 'a' * 700_000},
        {'raw': encode(b'Bcc: victim@example.test\r\n' + wire_message())},
        {'raw': encode(b'Resent-To: victim@example.test\r\n' + wire_message())},
        {'raw': encode(b'To: victim@example.test\r\n' + wire_message())},
        {'raw': encode(wire_message().replace(b'text/plain', b'text/html'))},
        {'raw': encode(wire_message().replace(b'From:', b'From: Alias <fake@example.test>\r\nFrom:', 1))},
    ],
)
def test_invalid_payload_is_rejected_before_provider_send(tmp_path, change):
    provider = FakeProvider()
    result = service(tmp_path, provider).send(**request(**change))
    assert result['status'] == 'rejected'
    assert result['retryable'] is False
    assert provider.calls == []


def test_acceptance_is_durable_and_a_changed_payload_cannot_reuse_id(tmp_path):
    provider = FakeProvider()
    first = service(tmp_path, provider).send(**request())
    assert first == expected_receipt(thread_id='thread-456')
    provider.sender = MailUnavailable('private oauth detail')
    restarted = service(tmp_path, provider)
    assert restarted.send(**request()) == first
    conflict = restarted.send(**request(raw=encode(wire_message(body='Changed evidence'))))
    assert conflict == {'status': 'rejected', 'retryable': False, 'message_id': MESSAGE_ID}
    assert len(provider.calls) == 1
    database = next((tmp_path / 'ledger').glob('*.sqlite3'))
    assert encode(wire_message()).encode() not in database.read_bytes()


def test_known_provider_rejection_can_be_retried_with_same_payload(tmp_path):
    provider = FakeProvider(outcome=MailDeliveryError('secret provider response', retryable=True))
    adapter = service(tmp_path, provider)
    assert adapter.send(**request()) == {'status': 'rejected', 'retryable': True, 'message_id': MESSAGE_ID}
    provider.outcome = None
    assert adapter.send(**request()) == expected_receipt(thread_id='thread-456')
    assert len(provider.calls) == 2


def request_for_recipient(recipient, *, sender=SENDER):
    message = build_message(sender, recipient, 'DW yêu cầu phản hồi', BODY, MESSAGE_ID)
    return request(raw=encode(message.as_bytes()), sender=sender, recipient=recipient)


@pytest.mark.parametrize('confirmed_not_sent', [False, True])
def test_confirmed_unsent_message_can_retry_with_corrected_recipient(tmp_path, confirmed_not_sent):
    provider = FakeProvider(outcome=(
        MailUncertain('lost response') if confirmed_not_sent else MailDeliveryError('rejected', retryable=True)
    ))
    adapter = service(tmp_path, provider)
    corrected = request_for_recipient('corrected@example.test')
    first = adapter.send(**request())
    assert first['status'] == ('uncertain' if confirmed_not_sent else 'rejected')
    if confirmed_not_sent:
        assert adapter.send(**corrected)['status'] == 'rejected'
        adapter.resolve(MESSAGE_ID, 'Confirmed absent in Gmail', confirmed_not_sent=True)
    assert adapter.receipt(**corrected)['status'] == 'rejected'
    assert len(provider.calls) == 1

    provider.outcome = None
    accepted = adapter.send(**corrected)
    assert accepted['status'] == 'accepted'
    assert accepted['recipient'] == corrected['recipient']
    assert adapter.send(**corrected) == accepted
    assert adapter.send(**request())['status'] == 'rejected'
    assert provider.calls == [request()['raw'], corrected['raw']]


def test_unsent_message_cannot_be_rebound_to_a_different_sender(tmp_path):
    provider = FakeProvider(outcome=MailDeliveryError('rejected', retryable=True))
    assert service(tmp_path, provider).send(**request())['status'] == 'rejected'

    sender = 'different@gmail.com'
    other_provider = FakeProvider(sender=sender)
    other_service = GmailSendService(sender, tmp_path / 'other-token.json', tmp_path / 'ledger', provider=other_provider)
    result = other_service.send(**request_for_recipient(RECIPIENT, sender=sender))
    assert result['status'] == 'rejected'
    assert other_provider.calls == []


@pytest.mark.parametrize(
    'resolution',
    [{'confirmed_not_sent': True}, {'gmail_message_id': 'recovered-123'}],
)
def test_rotated_sender_cannot_resolve_original_sender_intent(tmp_path, resolution):
    provider = FakeProvider(outcome=MailUncertain('lost response'))
    original_service = service(tmp_path, provider)
    assert original_service.send(**request())['status'] == 'uncertain'

    sender = 'different@gmail.com'
    other_service = GmailSendService(
        sender, tmp_path / 'other-token.json', tmp_path / 'ledger', provider=FakeProvider(sender=sender),
    )
    with pytest.raises(ValueError):
        other_service.resolve(MESSAGE_ID, 'Cannot reconcile another sender', **resolution)
    assert original_service.receipt(**request())['status'] == 'uncertain'


def test_missing_provider_authorization_does_not_poison_delivery(tmp_path):
    provider = FakeProvider(outcome=MailUnavailable('secret oauth response'))
    adapter = service(tmp_path, provider)
    assert adapter.send(**request()) == {'status': 'unavailable', 'retryable': False, 'message_id': MESSAGE_ID}
    provider.outcome = None
    assert adapter.send(**request()) == expected_receipt(thread_id='thread-456')


@pytest.mark.parametrize('outcome', [MailUncertain('secret response'), {'threadId': 'no-message-id'}, {'id': '../bad'}])
def test_uncertain_provider_outcome_is_held_for_reconciliation(tmp_path, outcome):
    provider = FakeProvider(outcome=outcome)
    uncertain = {'status': 'uncertain', 'retryable': False, 'message_id': MESSAGE_ID}
    assert service(tmp_path, provider).send(**request()) == uncertain
    provider.outcome = None
    restarted = service(tmp_path, provider)
    assert restarted.send(**request()) == uncertain
    assert len(provider.calls) == 1
    with pytest.raises(ValueError):
        restarted.resolve(MESSAGE_ID, '', confirmed_not_sent=True)
    with pytest.raises(ValueError):
        restarted.resolve(MESSAGE_ID, 'Checked Gmail', confirmed_not_sent=True, gmail_message_id='id')
    assert restarted.resolve(MESSAGE_ID, 'Checked Gmail, no provider record', confirmed_not_sent=True) == {
        'status': 'retry_allowed', 'message_id': MESSAGE_ID,
    }
    assert restarted.send(**request()) == expected_receipt(thread_id='thread-456')
    assert len(provider.calls) == 2


def test_crash_after_intent_survives_restart_and_can_record_provider_receipt(tmp_path):
    class SimulatedCrash(BaseException):
        pass

    provider = FakeProvider(outcome=SimulatedCrash())
    with pytest.raises(SimulatedCrash):
        service(tmp_path, provider).send(**request())
    restarted = service(tmp_path, provider)
    assert restarted.send(**request())['status'] == 'uncertain'
    assert restarted.resolve(MESSAGE_ID, 'Found matching Gmail message', gmail_message_id='recovered-42') == (
        expected_receipt('recovered-42')
    )
    assert restarted.send(**request()) == expected_receipt('recovered-42')
    assert len(provider.calls) == 1
    database = next((tmp_path / 'ledger').glob('*.sqlite3'))
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            'SELECT note FROM gmail_send_resolutions WHERE message_id = ?', (MESSAGE_ID,),
        ).fetchone() == ('Found matching Gmail message',)


def test_active_send_cannot_be_replayed_or_manually_released(tmp_path):
    started = threading.Event()
    finish = threading.Event()

    class BlockingProvider(FakeProvider):
        def send(self, raw):
            started.set()
            assert finish.wait(timeout=5)
            return super().send(raw)

    provider = BlockingProvider()
    adapter = service(tmp_path, provider)
    challenger = service(tmp_path, provider)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(adapter.send, **request())
        try:
            assert started.wait(timeout=2)
            assert challenger.send(**request())['status'] == 'uncertain'
            with pytest.raises(ValueError):
                challenger.resolve(MESSAGE_ID, 'Do not clear a running send', confirmed_not_sent=True)
        finally:
            finish.set()
        assert pending.result(timeout=2) == expected_receipt(thread_id='thread-456')
    assert len(provider.calls) == 1


def test_read_only_receipt_requires_exact_bytes_and_never_sends(tmp_path):
    provider = FakeProvider(outcome=MailUncertain('secret'))
    adapter = service(tmp_path, provider)
    assert adapter.receipt(**request())['status'] == 'not_found'
    assert adapter.send(**request())['status'] == 'uncertain'
    assert adapter.receipt(**request())['status'] == 'uncertain'
    assert adapter.receipt(**request(raw=encode(wire_message(body='Changed evidence'))))['status'] == 'rejected'
    adapter.resolve(MESSAGE_ID, 'Found matching Gmail message', gmail_message_id='recovered-42')
    provider.sender = MailUnavailable('secret response')
    assert adapter.receipt(**request()) == expected_receipt('recovered-42')
    assert len(provider.calls) == 1
