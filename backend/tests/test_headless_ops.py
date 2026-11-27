import json
import os
import subprocess
import sys

from app.service import run_once
from app.store import Store
from app.runtime import Runtime
from app.paths import BACKEND_ROOT


class Offline:
    def issues(self,repo): return []


def offline_env():
    return {key:value for key,value in os.environ.items() if key not in {'DW_OPERATOR_TOKEN','PYTHONUTF8','PYTHONIOENCODING'}} | {'DW_MAIL_MODE':'disabled'}


def cli(directory,*args,actor='admin',token_file=None):
    command=[sys.executable,'-m','app.worker_cli','--data-dir',str(directory),'--actor',actor]
    if token_file:
        command.extend(['--token-file',str(token_file)])
    return subprocess.run([*command,*args],cwd=BACKEND_ROOT,capture_output=True,text=True,encoding='utf-8',env=offline_env())


def test_daemon_check_has_no_http_server(tmp_path):
    process=subprocess.run([sys.executable,'-m','app.service','--data-dir',str(tmp_path),'--check'],cwd=BACKEND_ROOT,capture_output=True,text=True,encoding='utf-8',env=offline_env())
    assert process.returncode==0,process.stderr
    assert json.loads(process.stdout)['mode']=='headless'
    assert 'uvicorn' not in process.stdout
    assert not (tmp_path/'bootstrap-token.txt').exists()
    with Store(tmp_path/'digital-worker.sqlite3').transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0


def test_cli_configures_people_and_seven_workers(tmp_path):
    store=Store(tmp_path/'digital-worker.sqlite3'); store.bootstrap(tmp_path)
    result=cli(tmp_path,'set-email','--user','admin','--email','admin@example.test')
    assert result.returncode==0,result.stderr
    config=tmp_path/'project.json'
    config.write_text(json.dumps({'name':'CLI project','repo':'org/repo','appointments':{
        'DW-P01':{key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}}}),encoding='utf-8')
    result=cli(tmp_path,'configure-project','--file',str(config))
    assert result.returncode==0,result.stderr
    project=json.loads(result.stdout)
    actor=store.authenticate((tmp_path/'bootstrap-token.txt').read_text())
    assert len(store.workers(actor,project['id']))==7
    assert next(w for w in store.workers(actor,project['id']) if w['id']=='DW-P01')['state']=='active'
    assert 'token' not in result.stdout.lower()


def test_once_with_empty_project_does_not_invoke_ai_or_require_ui(tmp_path):
    store=Store(tmp_path/'state.sqlite3'); store.bootstrap(tmp_path)
    runtime=Runtime(store,github=Offline())
    result=run_once(runtime)
    assert result['mode']=='headless'
    assert result['processed'] is False


def test_cli_status_and_validation_errors_do_not_leak_credentials(tmp_path):
    store=Store(tmp_path/'digital-worker.sqlite3'); store.bootstrap(tmp_path)
    status=cli(tmp_path,'status')
    assert status.returncode==0
    assert json.loads(status.stdout)['mail']['mode']=='disabled'
    bad=cli(tmp_path,'set-email','--user','admin','--email','wrong')
    assert bad.returncode!=0
    assert 'Email không hợp lệ.' in bad.stderr


def test_cli_requires_token_belonging_to_selected_actor(tmp_path):
    store=Store(tmp_path/'digital-worker.sqlite3'); store.bootstrap(tmp_path)
    store.add_user('validator','Validator',['validator'],['*'],'fake-validator-token')
    token_file=tmp_path/'test-operator-token'
    token_file.write_text('fake-validator-token',encoding='utf-8')
    impersonation=cli(tmp_path,'status',token_file=token_file)
    assert impersonation.returncode!=0
    assert 'fake-validator-token' not in impersonation.stderr
    assert cli(tmp_path,'status',actor='validator').returncode!=0
    assert cli(tmp_path,'status',actor='validator',token_file=token_file).returncode==0


def test_invalid_appointment_rolls_back_project_and_earlier_appointments(tmp_path):
    store=Store(tmp_path/'digital-worker.sqlite3'); store.bootstrap(tmp_path)
    config=tmp_path/'project.json'
    assignment={key:'admin' for key in ('business_owner','work_assigner','validator','backup_validator','technical_owner')}
    config.write_text(json.dumps({'name':'CLI project','appointments':{
        'DW-P01':assignment,'DW-A01':{**assignment,'validator':'does-not-exist'}}}),encoding='utf-8')
    assert cli(tmp_path,'configure-project','--file',str(config)).returncode!=0
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM projects').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM workers').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM audit').fetchone()[0]==0


def test_configuration_redacts_free_text_before_audit_and_output(tmp_path):
    store=Store(tmp_path/'digital-worker.sqlite3'); store.bootstrap(tmp_path)
    config=tmp_path/'project.json'
    canary='synthetic-secret-canary'
    values={'name':'CLI project','framework_notes':'password='+canary}
    config.write_text(json.dumps({**values,'unrecognized_option':canary}),encoding='utf-8')
    assert cli(tmp_path,'configure-project','--file',str(config)).returncode!=0
    config.write_text(json.dumps(values),encoding='utf-8')
    result=cli(tmp_path,'configure-project','--file',str(config))
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['framework_notes']=='password=[redacted]'
    with store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM projects').fetchone()[0]==1
        assert all(canary not in row['detail'] for row in db.execute('SELECT detail FROM audit'))
