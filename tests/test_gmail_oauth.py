import json
import os
from stat import S_IMODE

import httpx
import pytest


SENDER = 'sender@example.test'
SCOPES = ['openid', 'email', 'https://www.googleapis.com/auth/gmail.send']


def token():
    return {'version': 1, 'sender': SENDER, 'subject': 'subject-one',
            'client_id': 'desktop.apps.googleusercontent.com', 'client_secret': 'synthetic-client-secret',
            'refresh_token': 'synthetic-refresh-token', 'token_uri': 'https://oauth2.googleapis.com/token',
            'scopes': SCOPES}


@pytest.fixture
def setup(tmp_path):
    from app.gmail_oauth import GmailAuthorization, write_token

    path = tmp_path / 'token.json'
    write_token(path, token())

    def client(handler):
        return GmailAuthorization(path, transport=httpx.MockTransport(handler))

    return path, client


def google_response(request, *, identity=SENDER, verified=True):
    if str(request.url) == 'https://oauth2.googleapis.com/token':
        assert b'grant_type=refresh_token' in request.content
        return httpx.Response(200, json={'access_token': 'synthetic-access-token', 'token_type': 'Bearer',
                                         'expires_in': 3600, 'scope': ' '.join(SCOPES)})
    if str(request.url) == 'https://openidconnect.googleapis.com/v1/userinfo':
        assert request.headers['Authorization'] == 'Bearer synthetic-access-token'
        return httpx.Response(200, json={'email': identity, 'email_verified': verified, 'sub': 'subject-one'})
    assert str(request.url) == 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send'
    assert request.method == 'POST'
    assert request.headers['Authorization'] == 'Bearer synthetic-access-token'
    assert json.loads(request.content) == {'raw': 'cmF3'}
    return httpx.Response(200, json={'id':'17a0abcdef','threadId':'17a0abcdef'})


def test_offline_refresh_verifies_mailbox_for_status_and_send(setup):
    path, client = setup
    seen = []

    def provider(request):
        seen.append(request.url.host)
        return google_response(request)

    auth = client(provider)
    assert auth.status() == {'ready': True, 'sender': SENDER}
    assert auth.send('cmF3') == {'id': '17a0abcdef', 'threadId': '17a0abcdef'}
    assert seen == ['oauth2.googleapis.com', 'openidconnect.googleapis.com',
                    'openidconnect.googleapis.com', 'gmail.googleapis.com']
    assert 'synthetic-access-token' not in path.read_text(encoding='utf-8')
    if os.name != 'nt':
        assert S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize('change', [
    {'token_uri': 'https://misconfigured.invalid/token'},
    {'scopes': [*SCOPES, 'https://mail.google.com/']},
])
def test_rejects_endpoints_and_scopes_before_network(setup, change):
    from app.mail_transport import MailUnavailable

    path, client = setup
    path.write_text(json.dumps({**token(), **change}), encoding='utf-8')
    auth = client(lambda request: pytest.fail('No HTTP request is permitted'))
    with pytest.raises(MailUnavailable):
        auth.status()


@pytest.mark.parametrize('verified,email', [(False, SENDER), (True, 'other@example.test')])
def test_unverified_mailbox_cannot_send(setup, verified, email):
    from app.mail_transport import MailUnavailable

    _, client = setup

    def provider(request):
        assert request.url.host != 'gmail.googleapis.com'
        return google_response(request, identity=email, verified=verified)

    with pytest.raises(MailUnavailable):
        client(provider).send('cmF3')


def test_mailbox_rotation_after_status_cannot_send_with_new_identity(setup):
    from app.gmail_oauth import write_token
    from app.mail_transport import MailUnavailable

    path, client = setup
    auth = client(google_response)
    assert auth.status()['sender'] == SENDER
    write_token(path, {**token(), 'sender': 'changed@example.test', 'subject': 'subject-two'})
    with pytest.raises(MailUnavailable):
        auth.send('cmF3')


@pytest.mark.parametrize('status, disposition', [
    (400, 'definite'), (429, 'retryable'), (302, 'uncertain'),
    (503, 'uncertain'), (200, 'uncertain'), ('timeout', 'uncertain'),
])
def test_post_outcome_classification_does_not_leak_provider_detail(setup, status, disposition):
    from app.mail_transport import MailDeliveryError, MailUncertain

    _, client = setup
    calls = []

    def provider(request):
        if request.url.host != 'gmail.googleapis.com':
            return google_response(request)
        calls.append(request)
        if status == 'timeout':
            raise httpx.ReadTimeout('synthetic-private-detail', request=request)
        return httpx.Response(status, text='synthetic-private-detail',
                              headers={'location':'https://misconfigured.invalid/send'})

    auth = client(provider)
    error_type = MailUncertain if disposition == 'uncertain' else MailDeliveryError
    with pytest.raises(error_type) as error:
        auth.send('cmF3')
    if disposition != 'uncertain':
        assert error.value.retryable is (disposition == 'retryable')
    assert len(calls) == 1
    assert 'synthetic-private-detail' not in str(error.value)
