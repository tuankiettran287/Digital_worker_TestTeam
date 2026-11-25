import json
from types import SimpleNamespace

import pytest

from app.connectors import GitHubClient


def raw_issue():
    return {'number':7,'state':'open','title':'Cart issue','body':'Original notes','labels':[{'name':'bug'}],
            'updated_at':'2026-11-23T00:00:00Z','html_url':'https://github.com/org/repo/issues/7'}


@pytest.mark.parametrize('state',['open','closed','pull_request'])
def test_live_source_reads_one_issue_and_rejects_closed_or_pr(monkeypatch,state):
    value=raw_issue()
    if state=='pull_request':
        value['pull_request']={}
    else:
        value['state']=state
    calls=[]
    monkeypatch.setattr('app.connectors.shutil.which',lambda _: 'C:/tools/gh.exe')
    def run(argv,**kwargs):
        calls.append((argv,kwargs))
        return SimpleNamespace(returncode=0,stdout=json.dumps(value).encode())
    monkeypatch.setattr('app.connectors.subprocess.run',run)
    result=GitHubClient().issue('org/repo',7)
    assert (result is not None)==(state=='open')
    assert calls[0][0]==['C:/tools/gh.exe','api','--method','GET','repos/org/repo/issues/7']
    assert calls[0][1]['shell'] is False


@pytest.mark.parametrize('invalid',[True,0,-1,'7'])
def test_live_source_rejects_invalid_issue_number(invalid):
    with pytest.raises(ValueError):
        GitHubClient().issue('org/repo',invalid)


def test_live_source_rejects_mismatched_issue_number(monkeypatch):
    value=raw_issue()
    value['number']=8
    monkeypatch.setattr('app.connectors.shutil.which',lambda _:'C:/tools/gh.exe')
    monkeypatch.setattr('app.connectors.subprocess.run',lambda *a,**kw:SimpleNamespace(returncode=0,stdout=json.dumps(value).encode()))
    with pytest.raises(RuntimeError):
        GitHubClient().issue('org/repo',7)
