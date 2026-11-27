"""Relocating code must not relocate existing accounts or expose developer tests."""

from fastapi.testclient import TestClient

from app.main import create_app
from app.paths import PROJECT_ROOT, configured_data_directory
from app.roles import WORKERS, load_skill
from app.service import data_directory
from app.mail_transport import MailConfig


def test_default_data_and_skills_survive_an_unrelated_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('DW_DATA_DIR', raising=False)
    assert configured_data_directory() == PROJECT_ROOT / 'data'
    assert data_directory() == PROJECT_ROOT / 'data'
    for worker in WORKERS:
        assert f'name: {worker.lower()}' in load_skill(worker)


def test_relative_environment_and_explicit_data_paths_stay_workspace_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('DW_DATA_DIR', 'data/ui-demo')
    assert data_directory() == PROJECT_ROOT / 'data/ui-demo'
    assert data_directory('data/other') == PROJECT_ROOT / 'data/other'
    assert data_directory(tmp_path) == tmp_path


def test_same_origin_frontend_loads_without_exposing_backend_or_ui_tests(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with TestClient(create_app(data_dir=tmp_path / 'state', background=False, ui_demo=True)) as client:
        index = client.get('/')
        assert index.status_code == 200 and 'DW Workspace' in index.text
        for asset in ('app.js', 'styles.css', 'dashboard.js', 'workspace.js', 'meetings.js'):
            assert client.get('/static/' + asset).status_code == 200
        for private in ('/static/tests/test_meetings_ui.cjs', '/static/app/main.py', '/backend/requirements.txt'):
            assert client.get(private).status_code == 404
        assert client.get('/api/meetings').status_code == 401


def test_relative_mail_configuration_still_refers_to_existing_root_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gmail = MailConfig.from_env({'DW_MAIL_MODE': 'gmail_mcp', 'DW_GMAIL_MCP_TOKEN_FILE': 'data/private/oauth.json',
                                'DW_DATA_DIR': 'data/custom'})
    assert gmail.mcp_token_file == PROJECT_ROOT / 'data/private/oauth.json'
    assert gmail.mcp_ledger_directory == PROJECT_ROOT / 'data/custom/gmail-mcp-ledger'
    spool = MailConfig.from_env({'DW_MAIL_MODE': 'spool', 'DW_MAIL_FROM': 'qa@example.test'})
    assert spool.spool_directory == PROJECT_ROOT / 'data/mail-spool'
