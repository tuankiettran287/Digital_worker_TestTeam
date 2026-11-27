"""Passwords stay private and account/session changes are atomic."""

import json
import os
import sqlite3
import subprocess
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import DomainError, Store, digest


PASSWORD = '  synthetic secret  '
REPLACEMENT = 'replacement secret  '


def account(directory, *, user_id='stable-id', username='Alice'):
    store = Store(directory / 'digital-worker.sqlite3')
    store.add_user(user_id, 'Account', ['owner', 'assigner', 'validator', 'technical'], ['*'], 'legacy-token')
    store.set_password(user_id, PASSWORD, username=username)
    return store


def test_bootstrap_creates_private_credentials_once_and_preserves_bearer(tmp_path):
    store = Store(tmp_path / 'digital-worker.sqlite3')
    store.bootstrap(tmp_path)
    path = tmp_path / 'bootstrap-login.json'
    assert path.exists()
    credentials = json.loads(path.read_text(encoding='utf-8'))
    assert set(credentials) == {'username', 'password'}
    assert credentials['username'] == 'admin'
    assert 12 <= len(credentials['password']) <= 128
    before = path.read_bytes()
    actor, session = store.password_login(**credentials)
    assert actor['id'] == store.session(session)['id'] == 'admin'
    assert credentials['password'] not in json.dumps(actor)
    assert store.authenticate((tmp_path / 'bootstrap-token.txt').read_text())['id'] == 'admin'
    store.bootstrap(tmp_path)
    assert path.read_bytes() == before
    if os.name == 'nt':
        acl = subprocess.run(['icacls', str(path)], capture_output=True, text=True, check=True).stdout
        assert '(I)' not in acl  # No inherited permissions expose the initial password.
    else:
        assert path.stat().st_mode & 0o777 == 0o600


def test_migration_keeps_ids_tokens_and_handles_case_colliding_ids(tmp_path):
    path = tmp_path / 'digital-worker.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE users(id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT UNIQUE NOT NULL,roles TEXT NOT NULL,projects TEXT NOT NULL)')
        db.executemany('INSERT INTO users VALUES(?,?,?,?,?)', [
            ('Admin', 'First', digest('first-token'), '["owner"]', '["*"]'),
            ('admin', 'Second', digest('second-token'), '["owner"]', '["*"]')])
    store = Store(path)
    assert store.authenticate('first-token')['id'] == 'Admin'
    assert store.authenticate('second-token')['id'] == 'admin'
    with store.transaction() as db:
        users = [dict(row) for row in db.execute('SELECT id,username,username_key,password_hash FROM users')]
    assert len({row['username'].casefold() for row in users}) == 2
    assert all(not row['password_hash'] for row in users)
    Store(path)
    assert store.authenticate('first-token')['username'] == users[0]['username']


def test_existing_default_admin_gets_password_without_replacing_token(tmp_path):
    store = Store(tmp_path / 'digital-worker.sqlite3')
    store.add_user('admin', 'Existing admin', ['owner'], ['*'], 'existing-token')
    store.bootstrap(tmp_path)
    credentials = json.loads((tmp_path / 'bootstrap-login.json').read_text())
    assert store.password_login(**credentials)[0]['id'] == 'admin'
    assert store.authenticate('existing-token')['name'] == 'Existing admin'
    store.set_password('admin', REPLACEMENT)
    (tmp_path / 'bootstrap-login.json').unlink()
    store.bootstrap(tmp_path)
    assert not (tmp_path / 'bootstrap-login.json').exists()
    assert store.password_login(credentials['username'], REPLACEMENT)[0]['id'] == 'admin'


def test_password_hashes_have_unique_salts_and_preserve_whitespace(tmp_path):
    from app.passwords import hash_password, verify_password

    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second
    method, rounds, salt, value = first.split('$')
    assert method == 'pbkdf2_sha256' and int(rounds) >= 600000
    assert len(bytes.fromhex(salt)) >= 16 and len(bytes.fromhex(value)) == 32
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first)
    assert not verify_password(PASSWORD.strip(), first)
    assert not verify_password(PASSWORD, 'invalid-hash')
    store = account(tmp_path)
    assert store.password_login('aLiCe', PASSWORD)[0]['id'] == 'stable-id'
    with pytest.raises(DomainError) as error:
        store.password_login('alice', PASSWORD.strip())
    assert error.value.status == 401


def test_username_uniqueness_is_separate_from_stable_id(tmp_path):
    store = account(tmp_path)
    store.add_user('another-id', 'Other', ['validator'], ['*'], 'other-token')
    with pytest.raises(DomainError) as error:
        store.set_password('another-id', REPLACEMENT, username='ALICE')
    assert error.value.status == 409
    assert store.authenticate('legacy-token')['id'] == 'stable-id'
    assert store.password_login('Alice', PASSWORD)[0]['username'] == 'Alice'


def test_generic_failures_have_dummy_kdf_and_persistently_throttle(tmp_path, monkeypatch):
    from app import passwords

    store = account(tmp_path)
    real_verify = passwords.verify_password
    verified = []

    def verify(value, encoded):
        verified.append(encoded)
        return real_verify(value, encoded)

    monkeypatch.setattr(passwords, 'verify_password', verify)
    errors = []
    for name in ('alice', 'missing-account'):
        with pytest.raises(DomainError) as error:
            store.password_login(name, 'wrong-password', client_key='same-client')
        errors.append((error.value.status, error.value.detail))
    assert errors[0] == errors[1]
    assert len(verified) == 2  # Unknown accounts still execute the password KDF.
    for _ in range(4):
        with pytest.raises(DomainError):
            store.password_login('alice', 'wrong-password', client_key='same-client')
    with pytest.raises(DomainError) as error:
        Store(store.path).password_login('alice', PASSWORD, client_key='same-client')
    assert error.value.status == 429
    with store.transaction() as db:
        db.execute('UPDATE login_attempts SET expires_at=0')
    assert store.password_login('alice', PASSWORD, client_key='same-client')[0]['id'] == 'stable-id'


@pytest.mark.parametrize('payload', [
    {'username': 'alice', 'password': 'private-value-too-long-' * 20},
    {'username': 'alice', 'password': {'secret': 'private-value'}},
    {'username': 'alice', 'password': 'private-value', 'extra': 'private-extra'},
    {'token': {'secret': 'private-token'}},
    {'username': 'alice', 'password': 'private-value', 'token': 'private-token'},
])
def test_login_validation_does_not_echo_any_credentials(tmp_path, payload):
    with TestClient(create_app(data_dir=tmp_path, background=False)) as client:
        response = client.post('/api/login', json=payload)
    assert response.status_code == 422
    assert 'private-' not in response.text
    assert 'input' not in response.text


def test_password_api_login_change_and_legacy_token_compatibility(tmp_path):
    store = account(tmp_path)
    with TestClient(create_app(data_dir=tmp_path, background=False)) as client:
        response = client.post('/api/login', json={'username': 'ALICE', 'password': PASSWORD})
        assert response.status_code == 200
        assert response.json()['user']['username'] == 'Alice'
        assert 'HttpOnly' in response.headers['set-cookie']
        old_session = client.cookies['dw_session']
        other_session = store.password_login('Alice', PASSWORD)[1]
        response = client.post('/api/account/password', json={'current_password': PASSWORD, 'new_password': REPLACEMENT})
        assert response.status_code == 200
        assert response.json()['user']['id'] == 'stable-id'
        assert client.cookies['dw_session'] not in (old_session, other_session)
        assert client.get('/api/me').status_code == 200
        for invalid in (old_session, other_session):
            with pytest.raises(DomainError):
                store.session(invalid)
        assert client.post('/api/login', json={'username': 'Alice', 'password': PASSWORD}).status_code == 401
        assert client.post('/api/login', json={'username': 'alice', 'password': REPLACEMENT}).status_code == 200
        assert client.post('/api/login', json={'token': 'legacy-token'}).status_code == 200
        assert client.get('/api/me', headers={'Authorization': 'Bearer legacy-token'}).status_code == 200


def test_password_change_errors_are_redacted_and_wrong_current_leaves_session(tmp_path):
    account(tmp_path)
    with TestClient(create_app(data_dir=tmp_path, background=False)) as client:
        client.post('/api/login', json={'username': 'Alice', 'password': PASSWORD}).raise_for_status()
        for payload in ({'current_password': 'private-short', 'new_password': 'private-short'},
                        {'current_password': PASSWORD, 'new_password': 'private-value-' * 20},
                        {'current_password': PASSWORD, 'new_password': {'secret': 'private-value'}}):
            response = client.post('/api/account/password', json=payload)
            assert response.status_code == 422
            assert 'private-' not in response.text and PASSWORD not in response.text
        assert client.post('/api/account/password', json={'current_password': 'wrong-password', 'new_password': REPLACEMENT}).status_code == 422
        assert client.get('/api/me').status_code == 200


def test_cli_password_reset_is_interactive_and_invalidates_sessions(tmp_path, monkeypatch, capsys):
    from app import manage

    store = account(tmp_path)
    old_session = store.password_login('Alice', PASSWORD)[1]
    monkeypatch.setenv('DW_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['manage', 'reset-password', '--id', 'stable-id', '--login-name', 'Renamed'])
    responses = iter([REPLACEMENT, REPLACEMENT])
    monkeypatch.setattr(manage.getpass, 'getpass', lambda prompt: next(responses))
    manage.main()
    output = capsys.readouterr()
    assert REPLACEMENT not in output.out + output.err
    assert store.password_login('renamed', REPLACEMENT)[0]['id'] == 'stable-id'
    with pytest.raises(DomainError):
        store.session(old_session)


def test_password_login_and_reset_cannot_leave_a_stale_session(tmp_path, monkeypatch):
    from app import passwords

    store = account(tmp_path)
    entered, resume = Event(), Event()
    real_verify = passwords.verify_password

    def verify(value, encoded):
        entered.set()
        assert resume.wait(5)
        return real_verify(value, encoded)

    monkeypatch.setattr(passwords, 'verify_password', verify)
    with ThreadPoolExecutor(max_workers=2) as pool:
        login = pool.submit(store.password_login, 'Alice', PASSWORD)
        assert entered.wait(5)
        reset = pool.submit(store.set_password, 'stable-id', REPLACEMENT)
        resume.set()
        _, stale = login.result(timeout=10)
        reset.result(timeout=10)
    with pytest.raises(DomainError):
        store.session(stale)
    assert store.password_login('Alice', REPLACEMENT)[0]['id'] == 'stable-id'


def test_cli_refuses_password_entry_when_terminal_would_echo(tmp_path, monkeypatch, capsys):
    from app import manage

    store = account(tmp_path)
    monkeypatch.setenv('DW_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['manage', 'set-password', '--id', 'stable-id'])

    def insecure_terminal(prompt):
        warnings.warn('Password input may be echoed', manage.getpass.GetPassWarning)
        return REPLACEMENT

    monkeypatch.setattr(manage.getpass, 'getpass', insecure_terminal)
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert error.value.code == 2
    assert REPLACEMENT not in capsys.readouterr().err
    assert store.password_login('Alice', PASSWORD)[0]['id'] == 'stable-id'


def test_login_attempt_records_are_bounded_and_api_returns_429(tmp_path):
    store = account(tmp_path)
    with store.transaction() as db:
        db.executemany('INSERT INTO login_attempts VALUES(?,1,?)',
                       [(f'old-key-{index}', 10_000_000_000) for index in range(10_000)])
    with TestClient(create_app(data_dir=tmp_path, background=False)) as client:
        for _ in range(5):
            response = client.post('/api/login', json={'username': 'Alice', 'password': 'wrong-password'})
            assert response.status_code == 401
        assert client.post('/api/login', json={'username': 'ALICE', 'password': PASSWORD}).status_code == 429
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM login_attempts').fetchone()[0] <= 10_000


def test_own_password_change_rejects_revoked_sessions_and_cannot_change_other_user(tmp_path):
    store = account(tmp_path)
    store.add_user('other-id', 'Other', ['validator'], ['*'], 'other-token')
    store.set_password('other-id', REPLACEMENT, username='Other')
    actor, token = store.password_login('Alice', PASSWORD)
    with pytest.raises(DomainError):
        store.change_password(token, REPLACEMENT, PASSWORD)
    assert store.session(token)['id'] == actor['id']
    _, fresh = store.change_password(token, PASSWORD, REPLACEMENT)
    with pytest.raises(DomainError) as error:
        store.change_password(token, REPLACEMENT, PASSWORD)
    assert error.value.status == 401
    assert store.session(fresh)['id'] == 'stable-id'
    assert store.password_login('Other', REPLACEMENT)[0]['id'] == 'other-id'


@pytest.mark.parametrize('value', ['x' * 11, 'x' * 129])
def test_password_limits_do_not_modify_existing_credentials(tmp_path, value):
    store = account(tmp_path)
    with pytest.raises(DomainError) as error:
        store.set_password('stable-id', value)
    assert error.value.status == 422
    assert value not in error.value.detail
    assert store.password_login('Alice', PASSWORD)[0]['id'] == 'stable-id'
