import json
import sys
from pathlib import Path

import pytest

from app.automation import AutomationExecutor
from app.automation_policy import automation_policy


def files(**values):
    return {path: {'text': text} for path, text in values.items()}


@pytest.mark.parametrize('dependency,expected,command', [
    ('@playwright/test', 'Playwright', ['npx', '--no-install', 'playwright', 'test']),
    ('vitest', 'Vitest', ['npx', '--no-install', 'vitest', 'run']),
    ('jest', 'Jest', ['npx', '--no-install', 'jest', '--runInBand']),
    ('cypress', 'Cypress', ['npx', '--no-install', 'cypress', 'run']),
])
def test_node_framework_has_manifest_evidence_and_executable_plan(dependency, expected, command):
    from app.frameworks import inspect_files
    result = inspect_files(files(**{'package.json': json.dumps({'devDependencies': {dependency: '^1'}}), 'tests/cart.spec.ts': 'test("cart", () => {})'}))
    suite = result['suites'][0]
    assert suite['framework'] == expected
    assert suite['evidence'] == ['package.json']
    assert suite['test_argv'] == command
    assert suite['workdir'] == '.'
    assert suite['language'] == 'TypeScript'


def test_react_alone_does_not_claim_a_testing_framework():
    from app.frameworks import inspect_files
    result = inspect_files(files(**{'package.json': '{"dependencies":{"react":"19"}}', 'src/App.tsx': 'export default App;'}))
    assert result['suites'] == []
    assert result['status'] == 'needs_input'


def test_monorepo_records_all_suites_without_guessing_one():
    from app.frameworks import inspect_files
    result = inspect_files(files(**{
        'frontend/package.json': '{"devDependencies":{"vitest":"3"}}',
        'backend/pytest.ini': '[pytest]', 'backend/tests/test_cart.py': 'def test_cart(): pass',
    }))
    assert {(s['framework'], s['workdir']) for s in result['suites']} == {('Vitest','frontend'),('pytest','backend')}
    assert result['selected'] is None
    assert result['status'] == 'needs_input'


def test_a01_auto_selects_nested_vitest_and_uses_native_controller_command(tmp_path):
    executor = object.__new__(AutomationExecutor)
    executor.root = tmp_path/'state'
    (tmp_path/'frontend').mkdir()
    (tmp_path/'frontend/package.json').write_text('{"devDependencies":{"vitest":"3"},"scripts":{"test":"echo injected"}}')
    plan = executor._plan(tmp_path, automation_policy(), 'job')
    assert Path(plan['cwd']) == tmp_path/'frontend'
    assert plan['tests'] == [['npx','--no-install','vitest','run']]
    assert plan['framework']['framework'] == 'Vitest'


def test_explicit_commands_remain_authoritative(tmp_path):
    executor = object.__new__(AutomationExecutor)
    executor.root = tmp_path/'state'
    plan = executor._plan(tmp_path, automation_policy({'test_commands': [[sys.executable,'-m','unittest']]}), 'job')
    assert plan['tests'] == [[sys.executable,'-m','unittest']]


def test_ambiguous_auto_plan_requires_suite_choice_instead_of_running_wrong_tests(tmp_path):
    executor = object.__new__(AutomationExecutor)
    executor.root = tmp_path/'state'
    (tmp_path/'package.json').write_text('{"devDependencies":{"vitest":"3","@playwright/test":"1"}}')
    with pytest.raises(ValueError, match='nhiều|Nhiều'):
        executor._plan(tmp_path, automation_policy(), 'job')


def discovery_fixture(tmp_path):
    from app.store import Store
    from app.framework_discovery import FrameworkDiscovery
    store = Store(tmp_path/'state.sqlite3')
    store.add_user('admin','Admin',['owner','assigner','validator','technical'],['*'],'token')
    actor = store.authenticate('token')
    project = store.create_project(actor, {'name':'Testing','repo':'org/repo'})

    class Repository:
        def prepare(self, repo, workspace, branch, **options):
            options['before_effect']()
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace/'package.json').write_text('{"devDependencies":{"vitest":"3"}}')
            return {'base_commit':'a'*40,'base_branch':'main'}

    class AI:
        def run(self, worker_id, payload, **kwargs):
            assert payload['task_kind'] == 'framework_discovery'
            assert 'package.json' in payload['repository_files']
            return {'summary':'Vitest detected','markdown':'Evidence: package.json','missing_information':[], 'evidence':['package.json']}

    return store, actor, project, FrameworkDiscovery(store, repository=Repository(), runner=AI())


def test_background_discovery_persists_evidence_and_reuses_cache_after_restart(tmp_path):
    from app.framework_discovery import FrameworkDiscovery
    store, actor, project, discovery = discovery_fixture(tmp_path)
    assert discovery.poll(project)
    profile = store.project(project['id'])['framework_profile']
    assert profile['status'] == 'detected'
    assert profile['commit'] == 'a'*40
    assert profile['suites'][0]['framework'] == 'Vitest'
    assert profile['analysis']['summary'] == 'Vitest detected'
    assert store.project(project['id'])['version'] == project['version']
    assert not FrameworkDiscovery(store, repository=object(), runner=object()).poll(store.project(project['id']))
    assert store.jobs(actor, project['id']) == []


def test_scan_from_previous_repo_cannot_overwrite_new_binding(tmp_path):
    store, actor, project, discovery = discovery_fixture(tmp_path)
    original = discovery.runner

    class RebindingAI:
        def run(self, *args, **kwargs):
            store.update_project(actor, project['id'], {**project, 'repo':'org/new'})
            return original.run(*args, **kwargs)

    discovery.runner = RebindingAI()
    discovery.poll(project)
    current = store.project(project['id'])
    assert current['repo'] == 'org/new'
    assert current['framework_profile'] == {}


def test_automatic_notes_do_not_leak_profile_from_another_repo():
    from app.frameworks import framework_notes
    assert framework_notes({'repo':'org/new','framework_profile':{'repo':'org/old','analysis':{'summary':'old secret'}}}) == ''


def test_discovery_failures_back_off_without_disabling_backlog(tmp_path):
    store, actor, project, discovery = discovery_fixture(tmp_path)

    class OfflineAI:
        def run(self, *args, **kwargs):
            raise RuntimeError('CLI unavailable')

    discovery.runner = OfflineAI()
    discovery.poll(project)
    current = store.project(project['id'])
    assert current['auto_sync']
    assert current['framework_profile']['status'] == 'error'
    assert not discovery.poll(current)


def test_selenium_library_does_not_claim_an_existing_junit_suite():
    from app.frameworks import inspect_files
    profile = inspect_files(files(**{'pom.xml':'<project><dependencies><dependency><artifactId>selenium-java</artifactId></dependency></dependencies></project>'}))
    assert profile['status'] == 'needs_input'
    assert profile['suites'] == []


def test_unittest_is_not_relabelled_as_pytest():
    from app.frameworks import inspect_files
    profile = inspect_files(files(**{'tests/test_cart.py':'import unittest\nclass CartTest(unittest.TestCase): pass'}))
    assert profile['selected']['framework'] == 'unittest'
    assert profile['selected']['test_argv'] == ['python','-m','unittest','discover','-s','tests']


def test_unittest_auto_plan_runs_sibling_test_directories(tmp_path):
    import subprocess
    from app.frameworks import inspect_files, metadata_files
    for folder in ('tests','tests/integration','tests/unit'):
        directory = tmp_path/folder
        directory.mkdir(exist_ok=True)
        (directory/'__init__.py').write_text('')
    for folder, name in [('integration','Cart'),('unit','Core')]:
        (tmp_path/f'tests/{folder}/test_{name.lower()}.py').write_text(
            f'import unittest\nclass {name}(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n')
    suite = inspect_files(metadata_files(tmp_path))['selected']
    result = subprocess.run([sys.executable,*suite['test_argv'][1:]], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0
    assert 'Ran 2 tests' in result.stderr


def test_separate_unittest_roots_cannot_silently_omit_a_suite():
    from app.frameworks import inspect_files
    profile = inspect_files(files(**{'tests/test_unit.py':'import unittest', 'e2e/test_browser.py':'import unittest'}))
    assert profile['status'] == 'needs_input'
    assert profile['selected'] is None
    assert {tuple(s['test_argv']) for s in profile['suites']} == {
        ('python','-m','unittest','discover','-s','tests'),
        ('python','-m','unittest','discover','-s','e2e')}


def test_many_backend_tests_do_not_hide_frontend_framework_manifest(tmp_path):
    from app.frameworks import inspect_files, metadata_files
    (tmp_path/'backend/tests').mkdir(parents=True)
    for index in range(90):
        (tmp_path/f'backend/tests/test_{index:03}.py').write_text('def test_ok(): pass')
    (tmp_path/'frontend').mkdir()
    (tmp_path/'frontend/package.json').write_text('{"devDependencies":{"vitest":"3"}}')
    profile = inspect_files(metadata_files(tmp_path))
    assert {suite['framework'] for suite in profile['suites']} == {'pytest','Vitest'}
    assert profile['selected'] is None


@pytest.mark.parametrize('workdir', ['frontend','./frontend','frontend/'])
def test_equivalent_configured_workdirs_select_the_same_suite(tmp_path, workdir):
    executor = object.__new__(AutomationExecutor)
    executor.root = tmp_path/'state'
    (tmp_path/'frontend').mkdir()
    (tmp_path/'frontend/package.json').write_text('{"devDependencies":{"@playwright/test":"1"}}')
    plan = executor._plan(tmp_path, automation_policy({'workdir':workdir}), 'job')
    assert Path(plan['cwd']) == tmp_path/'frontend'
    assert plan['tests'] == [['npx','--no-install','playwright','test']]


def test_approved_design_can_handoff_without_legacy_framework_notes(tmp_path):
    from app.runtime import Runtime
    store, actor, project, discovery = discovery_fixture(tmp_path)
    assert discovery.poll(project)
    project = store.project(project['id'])
    appointments = {key:actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    for worker in ('DW-T01','DW-A01'):
        store.commission(actor, project['id'], worker, appointments)
    job = store.enqueue(project['id'],'DW-T01','Cart cases',{'body':'TC: total equals 2'},'manual','cart','1','',actor['id'])
    claim = store.claim()
    store.finish(job['id'], claim['claim_token'], {'summary':'Cases ready','markdown':'TC: total equals 2','missing_information':[],'evidence':['cart']})
    artifact = store.detail(actor, job['id'])['artifacts'][-1]
    store.review(actor, job['id'], artifact['id'], 'approve','',1)
    runtime = Runtime(store, runner=object(), github=object())
    runtime.autonomy.approved_handoffs(project, {w['id']:w for w in store.workers(actor, project['id'])})
    assert any(job['worker_id'] == 'DW-A01' for job in store.jobs(actor, project['id']))


def test_long_survey_does_not_block_backlog_intake_and_keeps_ai_serial(tmp_path):
    import threading
    from app.runtime import Runtime
    store, actor, project, _ = discovery_fixture(tmp_path)
    appointments = {key:actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-T01', appointments)
    started, release, observed, finished = (threading.Event() for _ in range(4))

    class LongSurvey:
        def due(self, project): return True
        def poll(self, project):
            started.set()
            release.wait(5)

    class GitHub:
        def issues(self, repo):
            observed.set()
            return []

    runtime = Runtime(store, runner=object(), github=GitHub(), frameworks=LongSurvey())
    thread = threading.Thread(target=lambda:(runtime.tick(),finished.set()))
    thread.start()
    try:
        assert started.wait(2)
        assert observed.is_set()
        assert finished.wait(1)
        assert runtime.process_one() is False
    finally:
        release.set()
        thread.join(5)
        if getattr(runtime, 'framework_thread', None):
            runtime.framework_thread.join(5)


def test_meeting_worker_receives_detected_framework_without_manual_notes(tmp_path):
    from app.runtime import Runtime
    store, actor, project, discovery = discovery_fixture(tmp_path)
    discovery.poll(project)
    appointments = {key:actor['id'] for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    store.commission(actor, project['id'], 'DW-A01', appointments)

    class Opinion:
        def run(self, worker, payload, **kwargs):
            assert kwargs['meeting']
            notes = payload['project']['framework_notes']
            assert 'Vitest' in notes and 'package.json' in notes
            return {'summary':'Opinion','markdown':'Use existing Vitest','evidence':[],'missing_information':[]}

    runtime = Runtime(store, runner=Opinion(), github=object())
    room = runtime.meetings.create(actor, project['id'], {'title':'Test planning','agenda':'Discuss tests','participant_ids':['DW-A01']})
    runtime.meetings.start_round(actor, room['meeting']['id'])
    assert runtime.process_one()
    assert any(message['kind'] == 'dw' for message in runtime.meetings.detail(actor, room['meeting']['id'])['messages'])
