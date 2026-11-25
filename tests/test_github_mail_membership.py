"""Membership is verified before a DW message can leave its durable outbox."""
import json
import subprocess
from unittest.mock import Mock

import pytest

from app.connectors import GitHubClient
from app.store import DomainError
from test_email_notifications import office


class Membership:
    def __init__(self, allowed=True, before=None):
        self.allowed = allowed
        self.before = before

    def is_collaborator(self, repo, login):
        if self.before:
            self.before()
        if isinstance(self.allowed, Exception):
            raise self.allowed
        return self.allowed


def ready(office):
    store, actor, project, job, mail, transport = office
    store.set_email(actor, 'pm', 'assigned@example.test')
    store.set_github_login(actor, 'pm', 'github-pm')
    return store, actor, project, job, mail, transport


@pytest.mark.parametrize('allowed', [False, RuntimeError('private upstream details'), None, 'yes'])
def test_unverified_member_never_receives_and_can_recover(office, allowed):
    store, actor, project, job, mail, transport = ready(office)
    mail.github = Membership(allowed)
    mail.tick()
    item = mail.status(actor)['items'][0]
    assert item['state'] == 'waiting_membership'
    assert not transport.sent
    assert 'private upstream details' not in item['last_error']
    mail.github.allowed = True
    with store.transaction() as db:
        db.execute('UPDATE email_outbox SET next_attempt=NULL')
    mail.tick(); mail.tick()
    assert len(transport.sent) == 1
    assert mail.status(actor)['counts'] == {'accepted': 1}


@pytest.mark.parametrize('change', ['repo', 'login', 'email', 'claim', 'assignment'])
def test_configuration_change_during_github_check_blocks_old_message(office, change):
    store, actor, project, job, mail, transport = ready(office)
    def mutate():
        with store.transaction() as db:
            if change == 'repo':
                db.execute("UPDATE projects SET repo='other/repo' WHERE id=?", (project['id'],))
            elif change == 'login':
                db.execute("UPDATE users SET github_login='different-user' WHERE id='pm'")
            elif change == 'email':
                db.execute("UPDATE users SET email='new@example.test' WHERE id='pm'")
            elif change == 'claim':
                db.execute("UPDATE email_outbox SET claim_token='new-claim'")
            else:
                db.execute("UPDATE jobs SET status='superseded' WHERE id=?", (job['id'],))
    mail.github = Membership(True, mutate)
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'].get('accepted', 0) == 0
    if change == 'claim':
        with store.transaction() as db:
            assert db.execute('SELECT claim_token FROM email_outbox').fetchone()[0] == 'new-claim'


@pytest.mark.parametrize('missing', ['repo', 'login'])
def test_missing_repo_or_identity_holds_even_global_admin(office, missing):
    store, actor, project, job, mail, transport = ready(office)
    with store.transaction() as db:
        if missing == 'repo':
            db.execute("UPDATE projects SET repo='' WHERE id=?", (project['id'],))
            # Model a job originally received before any repository was assigned.
            db.execute("UPDATE jobs SET input=json_set(input,'$.project_repo','') WHERE id=?", (job['id'],))
        else:
            db.execute("UPDATE users SET github_login='' WHERE id='pm'")
    mail.github = Membership(True)
    mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'] == {'waiting_membership': 1}


def test_membership_checked_again_for_later_message(office):
    store, actor, project, job, mail, transport = ready(office)
    mail.github = Membership(True)
    mail.tick()
    store.retry(actor, job['id'], 'New AC requested')
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary':'Need another fact',
        'markdown':'AC-2', 'missing_information':['AC-2'], 'evidence':[]})
    mail.github.allowed = False
    mail.tick()
    assert len(transport.sent) == 1
    assert mail.status(actor)['counts'] == {'accepted': 1, 'waiting_membership': 1}


def test_old_completed_job_cannot_use_new_repos_membership(office):
    store, actor, project, job, mail, transport = ready(office)
    with store.transaction() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?", (job['id'],))
        store.audit(db, project['id'], job['id'], 'DW-A01', 'github_pr_merged')
    mail.github = Membership(False)
    mail.tick()
    assert mail.status(actor)['counts'] == {'waiting_membership': 1}
    store.update_project(actor, project['id'], {**project, 'repo': 'other/repo'})
    mail.github.allowed = True
    with store.transaction() as db:
        db.execute('UPDATE email_outbox SET next_attempt=NULL')
    mail.tick(); mail.tick()
    assert not transport.sent
    assert mail.status(actor)['counts'] == {'cancelled': 1}


def test_admin_identity_mapping_is_validated_unique_and_clearable(office):
    store, actor, *_ = office
    store.set_github_login(actor, 'pm', 'GitHub-PM')
    store.add_user('second', 'Other', ['validator'], ['*'], 'second-token')
    with pytest.raises(DomainError) as error:
        store.set_github_login(actor, 'second', 'github-pm')
    assert error.value.status == 409
    for bad in ('../pm', '@pm', 'a/b', '-pm', 'pm\r\nHeader', 'a'*40):
        with pytest.raises(DomainError) as error:
            store.set_github_login(actor, 'pm', bad)
        assert error.value.status == 422
    with pytest.raises(DomainError) as error:
        store.set_github_login({'id':'local-owner','roles':['owner'],'projects':['one']}, 'pm', 'new')
    assert error.value.status == 403
    store.set_github_login(actor, 'pm', '')
    store.set_github_login(actor, 'second', 'github-pm')
    with store.transaction() as db:
        assert db.execute("SELECT github_login FROM users WHERE id='second'").fetchone()[0] == 'github-pm'


def test_enterprise_managed_user_can_receive_as_collaborator(office):
    store, actor, project, job, mail, transport = ready(office)
    store.set_github_login(actor, 'pm', 'alice_acme')
    class ManagedUser:
        def is_collaborator(self, repo, login):
            assert (repo, login) == ('org/repo', 'alice_acme')
            return True
    mail.github = ManagedUser()
    mail.tick()
    assert len(transport.sent) == 1


@pytest.mark.parametrize('status,returncode,expected', [(204,0,True), (404,1,False),
    (200,0,None), (401,1,None), (403,1,None), (429,1,None), (500,1,None), (204,1,None)])
def test_collaborator_api_checks_status_not_public_read_access(monkeypatch, status, returncode, expected):
    from app import connectors
    monkeypatch.setattr(connectors.shutil, 'which', lambda _: 'gh.exe')
    def run(command, **kwargs):
        assert command == ['gh.exe','api','--hostname','github.com','--method','GET',
            '--include','repos/org/repo/collaborators/github-pm']
        assert kwargs['shell'] is False
        return Mock(returncode=returncode, stdout=f'HTTP/2.0 {status} response\r\n\r\n'.encode())
    monkeypatch.setattr(connectors.subprocess, 'run', run)
    if expected is None:
        with pytest.raises(RuntimeError):
            GitHubClient().is_collaborator('org/repo', 'github-pm')
    else:
        assert GitHubClient().is_collaborator('org/repo', 'github-pm') is expected


def test_membership_input_and_timeout_fail_closed(monkeypatch):
    from app import connectors
    monkeypatch.setattr(connectors.shutil, 'which', lambda _: 'gh.exe')
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('gh', 30)
    monkeypatch.setattr(connectors.subprocess, 'run', timeout)
    with pytest.raises(ValueError):
        GitHubClient().is_collaborator('org/repo', '../other')
    with pytest.raises(RuntimeError):
        GitHubClient().is_collaborator('org/repo', 'github-pm')


def test_cli_links_identity_with_authenticated_admin(tmp_path):
    from test_headless_ops import cli
    from app.store import Store
    store = Store(tmp_path/'digital-worker.sqlite3')
    store.bootstrap(tmp_path)
    result = cli(tmp_path, 'set-github-login', '--user','admin', '--login','github-pm')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['github_login'] == 'github-pm'
    with store.transaction() as db:
        assert db.execute("SELECT github_login FROM users WHERE id='admin'").fetchone()[0] == 'github-pm'
