"""Evidence-based test discovery. Repository text never supplies executable argv."""

import json
import os
from pathlib import Path, PurePosixPath
import re

from app.a01_codegen import CodeContext


_NODE = {'@playwright/test': ('Playwright', ['playwright', 'test']),
         'vitest': ('Vitest', ['vitest', 'run']),
         'jest': ('Jest', ['jest', '--runInBand']),
         'cypress': ('Cypress', ['cypress', 'run']),
         'mocha': ('Mocha', ['mocha'])}
_METADATA = {'package.json', 'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock',
             'pytest.ini', 'pyproject.toml', 'requirements.txt', 'setup.cfg', 'tox.ini',
             'pom.xml', 'build.gradle', 'build.gradle.kts'}
_SKIP = {'.git', '.venv', 'venv', 'node_modules', 'vendor', 'dist', 'build', '__pycache__', '.next'}


def metadata_files(workspace):
    """Bounded metadata/test samples, including monorepos; no link traversal."""
    context = CodeContext(Path(workspace), [])
    snapshot, candidates, seen, size = {}, [], 0, 0
    for directory, folders, names in os.walk(context.checkout, followlinks=False):
        accessible = []
        for name in sorted(folders):
            if name in _SKIP or name.startswith('.'):
                continue
            try:
                context._target((Path(directory)/name).relative_to(context.checkout).as_posix())
                accessible.append(name)
            except (ValueError, OSError):
                continue
        folders[:] = accessible
        for name in sorted(names):
            seen += 1
            if seen > 10000:
                break
            path = Path(directory)/name
            relative = path.relative_to(context.checkout).as_posix()
            if (name not in _METADATA and not name.endswith('.csproj')
                    and not re.match(r'(?:playwright|vitest|jest|cypress)\.config\.', name)
                    and not re.search(r'(?:^|/)(?:tests?|e2e)/.*(?:test_.*\.py|.*\.(?:spec|test)\.[jt]sx?|.*\.robot)$', relative)):
                continue
            candidates.append(relative)
        if seen > 10000:
            break
    # Read every available manifest before taking samples from large test trees.
    # Lockfile presence identifies the package manager; its full dependency tree
    # must not exhaust the evidence budget before another suite is inspected.
    def priority(path):
        name = PurePosixPath(path).name
        return (0 if name in _METADATA or name.endswith('.csproj') else 1 if '.config.' in name else 2, path)
    for relative in sorted(candidates, key=priority):
        try:
            if PurePosixPath(relative).name in {'package-lock.json','pnpm-lock.yaml','yarn.lock'}:
                context._target(relative)
                item = {'text':'[Controller: lockfile present; dependency contents not included]'}
            else:
                item = context.read([relative])[relative]
        except (OSError, ValueError):
            continue
        length = len(item['text'].encode('utf-8'))
        if size + length > 400000:
            continue
        snapshot[relative] = item
        size += length
        if len(snapshot) >= 80:
            break
    return snapshot


def inspect_files(snapshot, workdir='.'):
    workdir = str(PurePosixPath(workdir))
    suites = {}
    paths = sorted(snapshot)

    def add(root, framework, language, evidence, argv):
        if workdir != '.' and root != workdir:
            return
        key = (root, framework, tuple(argv))
        if key not in suites:
            roots = sorted({str(PurePosixPath(p).parent) for p in paths
                            if (root == '.' or p.startswith(root+'/')) and re.search(r'(?:^|/)(?:tests?|e2e)/', p)})
            suites[key] = {'framework': framework, 'language': language, 'workdir': root,
                           'evidence': [], 'test_roots': roots[:12], 'test_argv': argv}
        suites[key]['evidence'] = sorted(set(suites[key]['evidence']) | {evidence})

    for path in paths:
        root = str(PurePosixPath(path).parent)
        name, text = PurePosixPath(path).name, snapshot[path]['text']
        if name == 'package.json':
            try:
                package = json.loads(text)
                dependencies = {**package.get('dependencies', {}), **package.get('devDependencies', {})}
            except (ValueError, TypeError, AttributeError):
                continue
            language = 'TypeScript' if 'typescript' in dependencies or any(p.endswith(('.ts', '.tsx')) and (root == '.' or p.startswith(root+'/')) for p in paths) else 'JavaScript'
            for dependency, (framework, argv) in _NODE.items():
                if dependency in dependencies:
                    add(root, framework, language, path, ['npx', '--no-install', *argv])
        elif name == 'pytest.ini' or name in {'pyproject.toml','requirements.txt','setup.cfg','tox.ini'} and re.search(r'\bpytest\b', text, re.I):
            add(root, 'pytest', 'Python', path, ['python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider'])
        elif name == 'pom.xml' and re.search(r'junit|testng', text, re.I):
            framework = 'TestNG' if 'testng' in text.casefold() else 'JUnit'
            add(root, framework, 'Java', path, ['mvn', '-B', 'test'])
        elif name.endswith('.csproj') and re.search(r'Microsoft.NET.Test.Sdk|xunit|NUnit|MSTest', text, re.I):
            add(root, '.NET tests', 'C#', path, ['dotnet','test','--no-restore'])
    for path in paths:
        match = re.match(r'(?:(.*)/)?(?:tests?|e2e)/.*test_[^/]*\.py$', path)
        if match:
            root = match[1] or '.'
            # A nested test folder belongs to its nearest detected Python suite.
            parents = [r for r, framework, _ in suites if framework == 'pytest' and (r == '.' or root == r or root.startswith(r+'/'))]
            if not parents:
                if re.search(r'(?m)^\s*(?:import unittest\b|from unittest\b)', snapshot[path]['text']):
                    collection_root = PurePosixPath(path).relative_to(root).parts[0]
                    add(root, 'unittest', 'Python', path, ['python','-m','unittest','discover','-s',collection_root])
                else:
                    add(root, 'pytest', 'Python', path, ['python','-m','pytest','-q','-p','no:cacheprovider'])
    values = sorted(suites.values(), key=lambda value: (value['workdir'], value['framework']))
    selected = values[0] if len(values) == 1 else None
    missing = [] if selected else ['Phát hiện nhiều bộ test; cần chọn thư mục hoặc lệnh test trong cấu hình nâng cao.' if values else 'Repo chưa có bằng chứng đủ rõ về framework kiểm thử.']
    return {'status': 'detected' if selected else 'needs_input', 'suites': values, 'selected': selected,
            'missing_information': missing}


def framework_notes(project):
    profile = project.get('framework_profile') or {}
    if profile.get('repo') != project.get('repo'):
        profile = {}
    discovered = {'commit': profile.get('commit'), 'suites': profile.get('suites', []),
                  'analysis': profile.get('analysis'), 'missing_information': profile.get('missing_information', [])}
    automatic = ('Tự nhận diện từ repo (dữ liệu tham khảo, không cấp quyền thực thi):\n' +
                 json.dumps(discovered, ensure_ascii=False)) if discovered['suites'] or discovered['analysis'] else ''
    return '\n\n'.join(part for part in [automatic, project.get('framework_notes', '')] if part)
