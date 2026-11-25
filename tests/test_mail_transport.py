import smtplib
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path

import pytest

from app.mail_transport import (MailConfig, MailTransport, MailDeliveryError, MailUncertain,
                                build_message, validate_email)


def config(**changes):
    return MailConfig.from_env({'DW_MAIL_MODE':'gmail','DW_MAIL_FROM':'sender@gmail.com',
                               'DW_GMAIL_USER':'sender@gmail.com','DW_GMAIL_APP_PASSWORD':'abcd efgh ijkl mnop',**changes})


def message():
    return build_message('sender@gmail.com','reviewer@example.test','DW cần phản hồi',
                         'Dự án: Pilot\nCần xác minh lỗi.','<dw-test@digital-worker.local>')


class SMTP:
    def __init__(self,*args,**kwargs):
        self.events=[]
        self.fail=None
        self.reply=(250,b'accepted')
    def ehlo(self): self.events.append('ehlo')
    def starttls(self,**kwargs):
        assert kwargs['context'].check_hostname
        self.events.append('tls')
    def login(self,user,password):
        assert password=='abcdefghijklmnop'
        self.events.append('login')
        if self.fail=='auth': raise smtplib.SMTPAuthenticationError(535,b'secret')
    def mail(self,address): self.events.append('mail'); return (250,b'ok')
    def rcpt(self,address): self.events.append('rcpt'); return (250,b'ok')
    def data(self,data):
        self.events.append('data')
        assert b'Content-Type: text/plain' in data
        if self.fail=='lost': raise OSError('password=private')
        return self.reply
    def close(self): self.events.append('close')


@pytest.mark.parametrize('address',['x@y.test\r\nBcc: bad@y.test','A <x@y.test>','a@b.test,c@d.test','not-an-email'])
def test_reject_header_and_multiple_addresses(address):
    with pytest.raises(ValueError): validate_email(address)


def test_gmail_tls_and_intent_before_data(monkeypatch):
    smtp=SMTP()
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP',lambda *a,**k:smtp)
    result=MailTransport(config()).send(message(),'reviewer@example.test',before_data=lambda:smtp.events.append('intent'))
    assert result['status']=='accepted'
    assert smtp.events==['ehlo','tls','ehlo','login','mail','rcpt','intent','data','close']


def test_preflight_rejection_never_enters_data(monkeypatch):
    smtp=SMTP()
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP',lambda *a,**k:smtp)
    def revoked(): raise ValueError('revoked')
    with pytest.raises(ValueError,match='revoked'):
        MailTransport(config()).send(message(),'reviewer@example.test',before_data=revoked)
    assert 'data' not in smtp.events


def test_lost_data_reply_is_uncertain_and_redacted(monkeypatch):
    smtp=SMTP(); smtp.fail='lost'
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP',lambda *a,**k:smtp)
    with pytest.raises(MailUncertain) as error:
        MailTransport(config()).send(message(),'reviewer@example.test')
    assert 'private' not in str(error.value)


def test_auth_failure_is_permanent_and_pre_data(monkeypatch):
    smtp=SMTP(); smtp.fail='auth'
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP',lambda *a,**k:smtp)
    with pytest.raises(MailDeliveryError) as error:
        MailTransport(config()).send(message(),'reviewer@example.test')
    assert not error.value.retryable
    assert 'data' not in smtp.events


def test_spool_is_idempotent_not_sent(tmp_path):
    cfg=MailConfig.from_env({'DW_MAIL_MODE':'spool','DW_MAIL_FROM':'sender@gmail.com','DW_MAIL_SPOOL_DIR':str(tmp_path)})
    transport=MailTransport(cfg)
    first=transport.send(message(),'reviewer@example.test')
    assert first['status']=='spooled'
    assert transport.send(message(),'reviewer@example.test')==first
    assert len(list(tmp_path.glob('*.eml')))==1


@pytest.mark.parametrize('change',[{'DW_MAIL_MODE':'outlook'},{'DW_MAIL_FROM':'other@gmail.com'},
                                   {'DW_MAIL_SECURITY':'plain'},{'DW_GMAIL_APP_PASSWORD':''},
                                   {'DW_MAIL_TIMEOUT_SECONDS':'1000'}])
def test_invalid_live_configuration_is_rejected(change):
    with pytest.raises(ValueError): config(**change)


def test_email_trims_spaces_without_accepting_crlf():
    assert validate_email(' pilot@GMAIL.COM ') == 'pilot@gmail.com'
    with pytest.raises(ValueError):
        validate_email('pilot@gmail.com\r\n')


def test_vietnamese_message_is_seven_bit_and_uses_the_supplied_date():
    created = datetime(2026, 11, 25, 9, 30, tzinfo=timezone.utc)
    message = build_message(
        'sender@gmail.com', 'reviewer@example.test', 'DW cần phản hồi',
        'Cần xác minh lỗi.', '<dw-test@digital-worker.local>', date=created,
    )
    raw = message.as_bytes()
    assert raw.isascii()
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    assert parsed['Date'].datetime == created
    assert parsed['Subject'] == 'DW cần phản hồi'
    assert parsed.get_content().strip() == 'Cần xác minh lỗi.'


def test_mail_rejection_does_not_send_rcpt(monkeypatch):
    smtp = SMTP()
    smtp.mail = lambda address: (550, b'private')
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP', lambda *a, **k: smtp)
    with pytest.raises(MailDeliveryError) as error:
        MailTransport(config()).send(message(), 'reviewer@example.test')
    assert not error.value.retryable
    assert 'rcpt' not in smtp.events
    assert 'data' not in smtp.events


def test_callback_os_error_is_propagated_and_no_data_is_sent(monkeypatch):
    smtp = SMTP()
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP', lambda *a, **k: smtp)
    persist_failure = OSError('Callback failed to persist intent')

    def persist():
        raise persist_failure

    with pytest.raises(OSError) as error:
        MailTransport(config()).send(message(), 'reviewer@example.test', before_data=persist)
    assert error.value is persist_failure
    assert 'data' not in smtp.events
    assert smtp.events[-1] == 'close'


@pytest.mark.parametrize('code', [250, 451, 554, 354, -1])
def test_final_data_reply_has_only_one_acceptance_and_known_rejections(monkeypatch, code):
    smtp = SMTP()
    smtp.reply = (code, b'private')
    monkeypatch.setattr('app.mail_transport.smtplib.SMTP', lambda *a, **k: smtp)
    transport = MailTransport(config())
    if code == 250:
        assert transport.send(message(), 'reviewer@example.test')['status'] == 'accepted'
    elif code in (451, 554):
        with pytest.raises(MailDeliveryError) as error:
            transport.send(message(), 'reviewer@example.test')
        assert error.value.retryable == (code == 451)
        assert 'private' not in str(error.value)
    else:
        with pytest.raises(MailUncertain):
            transport.send(message(), 'reviewer@example.test')


def test_spool_never_publishes_partial_message_on_flush_failure(tmp_path, monkeypatch):
    cfg = MailConfig.from_env({
        'DW_MAIL_MODE': 'spool',
        'DW_MAIL_FROM': 'sender@gmail.com',
        'DW_MAIL_SPOOL_DIR': str(tmp_path),
    })
    transport = MailTransport(cfg)

    def fail_flush(file_descriptor):
        assert list(tmp_path.glob('*.eml')) == []
        raise OSError('private filesystem path')

    with monkeypatch.context() as patch:
        patch.setattr('app.mail_transport.os.fsync', fail_flush)
        with pytest.raises(MailDeliveryError) as error:
            transport.send(message(), 'reviewer@example.test')
        assert error.value.retryable
        assert 'private filesystem path' not in str(error.value)
    assert list(tmp_path.iterdir()) == []
    result = transport.send(message(), 'reviewer@example.test')
    assert Path(result['path']).read_bytes() == message().as_bytes()


def test_spool_reconciles_identical_concurrent_publication(tmp_path, monkeypatch):
    import os

    cfg = MailConfig.from_env({
        'DW_MAIL_MODE': 'spool',
        'DW_MAIL_FROM': 'sender@gmail.com',
        'DW_MAIL_SPOOL_DIR': str(tmp_path),
    })
    transport = MailTransport(cfg)
    real_link = os.link
    publications = []

    def simultaneous_publish(source, destination):
        publications.append(destination)
        real_link(source, destination)
        real_link(source, destination)

    monkeypatch.setattr('app.mail_transport.os.link', simultaneous_publish)
    result = transport.send(message(), 'reviewer@example.test')
    assert len(publications) == 1
    assert list(tmp_path.iterdir()) == [Path(result['path'])]
    assert Path(result['path']).read_bytes() == message().as_bytes()
