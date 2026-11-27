"""Real Codex/Git/pytest + durable reports over an isolated QA repository; no GitHub writes."""

import argparse
import json
from pathlib import Path
import secrets
import sys

from app.a01_codegen import AutomationCoder
from app.automation import AutomationExecutor
from app.repository import GitRepository
from app.runtime import Runtime
from app.store import Store, now
from scripts.smoke_a01 import GitHubFacade, git


class LocalOnlyFacade(GitHubFacade):
    def transport(self, argv, **options):
        if 'push' in argv or 'fetch' in argv or 'pull' in argv:
            raise AssertionError('QA smoke forbids remote Git effects')
        if Path(argv[0]).stem.casefold() == 'gh':
            if argv[1:3] != ['repo', 'clone'] and not (argv[1:3] == ['api', '--method'] and argv[3] == 'GET'):
                raise AssertionError('QA smoke forbids GitHub mutation')
        return super().transport(argv, **options)

    def publish_work(self, **values):
        raise AssertionError('QA smoke forbids GitHub comments')

    def publish_bug(self, **values):
        raise AssertionError('QA smoke forbids GitHub issues')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, help='New isolated writable directory, never the demo data directory.')
    parser.add_argument('--auto-framework', action='store_true', help='Leave framework notes and commands empty; exercise auto discovery in A01.')
    args = parser.parse_args()
    directory = Path(args.directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    source = directory / 'source'
    source.mkdir()
    git(source, 'init', '--initial-branch=main')
    (source / 'tests').mkdir()
    (source / 'cart.py').write_text('''class Cart:
    def __init__(self, items=None, coupon=None):
        self.items = list(items or [])
        self.coupon = coupon
    def add(self, price):
        self.items.append(price)
    def apply_coupon(self, code):
        if code != "SAVE10":
            raise ValueError("Invalid coupon")
        self.coupon = code
    def total(self):
        subtotal = sum(self.items)
        return subtotal * 90 // 100 if self.coupon == "SAVE10" else subtotal
    def reload(self):
        return Cart(self.items, self.coupon)
''', encoding='utf-8')
    (source / 'tests/conftest.py').write_text('import pytest\nfrom cart import Cart\n\n@pytest.fixture\ndef cart():\n    return Cart()\n', encoding='utf-8')
    (source / 'tests/test_existing.py').write_text('def test_empty_cart(cart):\n    assert cart.total() == 0\n', encoding='utf-8')
    (source / 'README.md').write_text('QA ONLY local synthetic repository. No GitHub backlog or provider calls. Use existing cart fixture. Product code is cart.py; automation under tests/.', encoding='utf-8')
    git(source, 'add', '.')
    git(source, '-c', 'user.name=QA Fixture', '-c', 'user.email=qa@example.test', 'commit', '-m', 'QA fixture')

    store = Store(directory / 'state/digital-worker.sqlite3')
    store.bootstrap(directory / 'state')
    actor = store.authenticate((directory / 'state/bootstrap-token.txt').read_text(encoding='utf-8'))
    project = store.create_project(actor, {'name': 'QA ONLY · Read-only Testing smoke', 'repo': 'synthetic/pilot',
        'auto_sync': False, 'framework_notes': '' if args.auto_framework else 'Python pytest; read cart.py and tests/conftest.py, reuse cart fixture. Write tests/test_discount.py. No network or browser is needed. Product source may be read but not modified.',
        'automation': {'test_commands': [] if args.auto_framework else [[sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider']], 'max_fix_rounds': 2}})
    assert project['github_mode'] == 'read_only'
    people = {key: actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-A01', people)
    job = store.enqueue(project['id'], 'DW-A01', 'QA ONLY · Automate approved cart test', {
        'approved_testcase': True,
        'testcase_approval': {'kind': 'work_assigner_confirmation', 'actor_id': actor['id'], 'at': now(), 'location': 'workspace'},
        'body': 'Approved TC-1: use cart fixture; add price100, apply SAVE10, assert total90; reload using Cart.reload and assert coupon SAVE10 and total90 persist. Preserve original existing test and product code. QA fixture only.'},
        'manual', 'qa-read-only', secrets.token_hex(8), '', actor['id'])
    facade = LocalOnlyFacade(source)
    repository = GitRepository(runner=facade.transport)
    executor = AutomationExecutor(store, repository=repository, coder=AutomationCoder(timeout=180))
    runtime = Runtime(store, github=facade, writer=facade, automation=executor)
    print('Running real Codex + local pytest; all remote mutation methods are blocked.', flush=True)
    assert runtime.process_one()
    detail = store.detail(actor, job['id'])
    if detail['job']['status'] != 'awaiting_review':
        raise RuntimeError('Local automation did not reach review: ' + detail['job']['status'] + ' ' + detail['job']['error'])
    artifact = detail['artifacts'][-1]
    execution = artifact['result']['execution']
    assert execution['publication'] == 'local' and execution['phase'] == 'local_completed'
    assert execution['test_status'] == 'passed' and execution['patch'] and not execution['pr_url']
    assert facade.effects == ['local_clone'] and not facade.prs
    store.review(actor, job['id'], artifact['id'], 'approve', 'QA only: actual local pytest evidence checked.', 1)
    store.complete(actor, job['id'], 'QA only: local test and report handoff.', 1)
    runtime.reports.reconcile()
    report = runtime.reports.job(actor, job['id'])['items'][-1]
    assert not report['draft'] and report['test_status'] == 'passed' and not report['verified']
    files = {kind: str(runtime.reports.file(actor, job['id'], kind)) for kind in ('md','html','zip')}
    evidence = {'scenario': 'QA ONLY local fixture, not a user project backlog', 'real_codex': True,
        'automatic_framework': args.auto_framework, 'framework_notes_empty': not project['framework_notes'],
        'real_git_and_pytest': True, 'project_id': project['id'], 'job_id': job['id'], 'github_mode': project['github_mode'],
        'publication': execution['publication'], 'test_status': execution['test_status'], 'checks': execution['checks'],
        'changed_files': execution['changed_files'], 'report_files': files, 'github_mutations': 0, 'email_sent': False}
    (directory / 'result.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'passed', 'github_mode': 'read_only', 'tests': 'passed', 'reports': list(files),
                      'github_mutations': 0, 'directory': str(directory)}), flush=True)


if __name__ == '__main__':
    main()
