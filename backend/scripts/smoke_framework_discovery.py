"""Real Codex and native Git framework survey; all GitHub transport is local."""

import argparse
import json
from pathlib import Path

from app.framework_discovery import FrameworkDiscovery
from app.repository import GitRepository
from app.store import Store
from scripts.smoke_a01 import git
from scripts.smoke_read_only import LocalOnlyFacade


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    args = parser.parse_args()
    directory = Path(args.directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    source = directory/'source'
    source.mkdir()
    git(source, 'init', '--initial-branch=main')
    (source/'frontend/tests').mkdir(parents=True)
    (source/'frontend/package.json').write_text(json.dumps({'name':'qa-framework-fixture',
        'devDependencies':{'vitest':'3.0.0','typescript':'5.0.0'}}), encoding='utf-8')
    (source/'frontend/tests/cart.test.ts').write_text('import {test,expect} from "vitest";\ntest("cart",()=>expect(1+1).toBe(2));\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, '-c','user.name=QA Fixture','-c','user.email=qa@example.test','commit','-m','QA framework fixture')
    store = Store(directory/'state/digital-worker.sqlite3')
    store.bootstrap(directory/'state')
    actor = store.authenticate((directory/'state/bootstrap-token.txt').read_text(encoding='utf-8'))
    project = store.create_project(actor, {'name':'QA ONLY · Auto framework survey','repo':'synthetic/pilot'})
    facade = LocalOnlyFacade(source)
    discovery = FrameworkDiscovery(store, repository=GitRepository(runner=facade.transport))
    assert discovery.poll(project)
    profile = store.project(project['id'])['framework_profile']
    assert profile['status'] == 'detected', profile.get('error', profile['status'])
    assert profile['suites'][0]['framework'] == 'Vitest'
    assert profile['suites'][0]['workdir'] == 'frontend'
    assert profile['suites'][0]['language'] == 'TypeScript'
    assert profile['analysis']['evidence']
    assert facade.effects == ['local_clone']
    assert store.jobs(actor, project['id']) == []
    result = {'status':'passed','real_codex':True,'real_git':True,'github_mutations':0,'commands_executed':0,
              'project_id':project['id'],'framework':'Vitest','language':'TypeScript','workdir':'frontend',
              'profile_status':profile['status'],'evidence':profile['analysis']['evidence']}
    (directory/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
