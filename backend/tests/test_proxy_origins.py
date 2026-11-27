"""Keep CSRF checks while supporting one explicitly configured tunnel origin."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


PUBLIC = 'https://workspace-8765.example.devtunnels.ms'
PUBLIC_HOST = 'workspace-8765.example.devtunnels.ms'
PASSWORD = 'proxy-test-password-123'


def application(tmp_path, monkeypatch, public=PUBLIC):
    if public is None:
        monkeypatch.delenv('DW_PUBLIC_ORIGIN', raising=False)
    else:
        monkeypatch.setenv('DW_PUBLIC_ORIGIN', public)
    app = create_app(data_dir=tmp_path, background=False, ui_demo=True)
    app.state.store.add_user('proxy-user', 'Proxy user', ['owner'], ['*'], 'proxy-test-token')
    app.state.store.set_password('proxy-user', PASSWORD)
    return app


def login(client, origin, **headers):
    return client.post('/api/login', headers={'origin': origin, **headers},
                       json={'username': 'proxy-user', 'password': PASSWORD})


def test_configured_tunnel_rewritten_http_origin_with_https_forwarding(tmp_path, monkeypatch):
    with TestClient(application(tmp_path, monkeypatch), base_url='https://localhost:8765') as client:
        response = login(client, 'http://localhost:8765', **{'x-forwarded-host': PUBLIC_HOST, 'x-forwarded-proto': 'https'})
        assert response.status_code == 200
        assert client.get('/api/me').json()['user']['id'] == 'proxy-user'
        assert 'Secure' in response.headers['set-cookie']


def test_tunnel_rewrite_is_not_trusted_without_explicit_configuration(tmp_path, monkeypatch):
    with TestClient(application(tmp_path, monkeypatch, None), base_url='https://localhost:8765') as client:
        assert login(client, 'http://localhost:8765', **{'x-forwarded-host': PUBLIC_HOST, 'x-forwarded-proto': 'https'}).status_code == 403


def test_configured_external_origin_with_local_host_and_preserved_origin(tmp_path, monkeypatch):
    with TestClient(application(tmp_path, monkeypatch), base_url='http://127.0.0.1:8765') as client:
        assert login(client, PUBLIC).status_code == 200


@pytest.mark.parametrize('origin,forwarded_host', [
    ('https://untrusted.example', PUBLIC_HOST),
    (PUBLIC + '.untrusted.example', PUBLIC_HOST),
    ('null', PUBLIC_HOST),
    ('http://localhost:8765', 'other-8765.example.devtunnels.ms'),
    ('http://localhost:8766', PUBLIC_HOST),
    ('http://localhost:8765', PUBLIC_HOST + ', untrusted.example'),
    (PUBLIC + ':0', PUBLIC_HOST),
    (PUBLIC + '?', PUBLIC_HOST),
    (PUBLIC + '#', PUBLIC_HOST),
    ('http://localhost:8765', PUBLIC_HOST + ':0'),
])
def test_foreign_origins_and_wrong_proxy_hosts_remain_blocked(tmp_path, monkeypatch, origin, forwarded_host):
    with TestClient(application(tmp_path, monkeypatch), base_url='https://localhost:8765') as client:
        assert login(client, origin, **{'x-forwarded-host': forwarded_host, 'x-forwarded-proto': 'https'}).status_code == 403


def test_preserved_public_host_is_allowed_but_other_hosts_are_rejected(tmp_path, monkeypatch):
    with TestClient(application(tmp_path, monkeypatch), base_url=PUBLIC) as client:
        assert client.get('/api/health').status_code == 200
        assert login(client, PUBLIC).status_code == 200
        assert client.get('/api/health', headers={'host': 'untrusted.example'}).status_code == 400


def test_loopback_login_still_works_with_tunnel_configuration(tmp_path, monkeypatch):
    with TestClient(application(tmp_path, monkeypatch), base_url='http://127.0.0.1:8765') as client:
        response = login(client, 'http://127.0.0.1:8765')
        assert response.status_code == 200
        assert 'Secure' not in response.headers['set-cookie']


@pytest.mark.parametrize('public', ['*', 'https://*.devtunnels.ms', 'https://user:secret@example.test',
                                     'https://example.test/path', 'https://example.test?token=secret', 'null',
                                     'https://example.test:0', 'https://example.test?', 'https://example.test#'])
def test_invalid_public_origin_fails_closed(tmp_path, monkeypatch, public):
    monkeypatch.setenv('DW_PUBLIC_ORIGIN', public)
    with pytest.raises(ValueError, match='DW_PUBLIC_ORIGIN'):
        create_app(data_dir=tmp_path, background=False, ui_demo=True)
