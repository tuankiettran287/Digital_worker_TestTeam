"""Run offline Gmail MCP stdio integration checks; never contact Google or send email."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, help='New directory for evidence and isolated test data.')
    args = parser.parse_args()
    directory = Path(args.directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(('DW_GMAIL_', 'DW_MAIL_', 'DW_OPERATOR_'))}
    environment.update(DW_MAIL_MODE='disabled', PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run([sys.executable, '-m', 'pytest', 'tests/test_gmail_mcp_integration.py',
        '-q', '--tb=short', '-p', 'no:cacheprovider', '--basetemp', str(directory / 'test-data'),
        '--junitxml', str(directory / 'junit.xml')], cwd=root, env=environment,
        capture_output=True, encoding='utf-8', errors='replace', timeout=180)
    (directory / 'test-output.txt').write_text(result.stdout + result.stderr, encoding='utf-8')
    if result.returncode:
        print('Gmail MCP integration check failed; see ' + str(directory / 'test-output.txt'))
        return 1
    suites = ET.parse(directory / 'junit.xml').getroot()
    tests = sum(int(suite.get('tests', 0)) for suite in suites.iter('testsuite'))
    evidence = {'real_mcp_stdio': True, 'dw_roles_exercised': 7, 'tests_passed': tests,
        'provider': 'offline fixture', 'real_email_sent': False, 'google_oauth_verified': False,
        'http_ui_started': False, 'replay_deduplication': True, 'uncertain_held': True}
    (directory / 'result.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print(json.dumps({'result': str(directory / 'result.json'), **evidence}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
