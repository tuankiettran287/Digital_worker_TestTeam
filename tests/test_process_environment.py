import os
import sys
from app.process_environment import child_environment
from app.repository import GitRepository


def test_mail_and_operator_secrets_never_enter_worker_child_environment(monkeypatch):
    monkeypatch.setenv('DW_GMAIL_APP_PASSWORD','synthetic-sensitive-value')
    monkeypatch.setenv('DW_OPERATOR_TOKEN','synthetic-operator-value')
    monkeypatch.setenv('DW_MAIL_FROM','sender@gmail.com')
    monkeypatch.setenv('PATH',os.environ['PATH'])
    result=child_environment()
    assert 'DW_GMAIL_APP_PASSWORD' not in result
    assert 'DW_OPERATOR_TOKEN' not in result
    assert 'DW_MAIL_FROM' not in result
    assert result['PATH']


def test_native_technical_process_cannot_read_gmail_secret(monkeypatch):
    monkeypatch.setenv('DW_GMAIL_APP_PASSWORD','synthetic-sensitive-value')
    monkeypatch.setenv('DW_OPERATOR_TOKEN','synthetic-operator-value')
    result=GitRepository._native([sys.executable,'-c','import os; print(os.getenv("DW_GMAIL_APP_PASSWORD")); print(os.getenv("DW_OPERATOR_TOKEN"))'])
    assert result.strip().splitlines()==['None','None']
