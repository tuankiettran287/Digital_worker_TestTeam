"""Operate Digital Worker using an authenticated local account."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys

from app.connectors import GitHubClient, _redact_payload, redact
from app.roles import WORKERS
from app.runtime import Runtime
from app.service import data_directory, load_environment, use_utf8_stdio
from app.store import DomainError, Store


PROJECT_FIELDS = {
    'github_mode',
    'name', 'repo', 'framework_notes', 'auto_sync', 'bug_autopublish',
    'bug_handoff_kind', 'bug_handoff_target', 'monitor_interval_seconds',
    'team_autonomy', 'handoff_routes', 'automation', 'actions',
}
APPOINTMENT_FIELDS = {
    'business_owner', 'work_assigner', 'validator', 'backup_validator', 'technical_owner',
}


class ProjectConfigurationStore(Store):
    """Reuse the existing Store operations in a single configuration transaction."""

    _config_db = None

    @contextmanager
    def transaction(self):
        if self._config_db is not None:
            yield self._config_db
        else:
            with super().transaction() as db:
                yield db

    @contextmanager
    def configuration(self):
        with super().transaction() as db:
            self._config_db = db
            try:
                yield
            finally:
                self._config_db = None


def authenticate(store, args):
    token = os.getenv('DW_OPERATOR_TOKEN', '')
    if args.token_file:
        token = Path(args.token_file).read_text(encoding='utf-8-sig')
    elif not token and args.actor == 'admin':
        path = store.path.parent / 'bootstrap-token.txt'
        if path.is_file():
            token = path.read_text(encoding='utf-8-sig')
    if not token.strip():
        raise DomainError(401, 'Cần mã tài khoản qua --token-file hoặc DW_OPERATOR_TOKEN.')
    actor = store.authenticate(token.strip())
    if actor['id'] != args.actor:
        raise DomainError(401, 'Mã tài khoản không khớp với --actor.')
    return actor


def configure_project(store, actor, path):
    values = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(values, dict) or set(values) - PROJECT_FIELDS - {'id', 'appointments'}:
        raise DomainError(422, 'Cấu hình dự án có trường không hợp lệ.')
    project_id = values.pop('id', None)
    if project_id is not None and (not isinstance(project_id, str) or not project_id.strip()):
        raise DomainError(422, 'ID dự án không hợp lệ.')

    for field, maximum in {'name': 150, 'repo': 250, 'framework_notes': 20000,
                           'bug_handoff_kind': 10, 'bug_handoff_target': 100}.items():
        if field in values:
            value = values[field]
            if not isinstance(value, str) or len(value.strip()) > maximum:
                raise DomainError(422, f'Giá trị {field} không hợp lệ.')
            values[field] = value.strip()
    if ('name' in values or not project_id) and not values.get('name'):
        raise DomainError(422, 'Cần tên dự án.')
    if values.get('repo'):
        values['repo'] = GitHubClient.normalize_repo(values['repo'])
    for field in ('name', 'framework_notes'):
        if field in values:
            values[field] = redact(values[field])
    for field in ('auto_sync', 'bug_autopublish', 'team_autonomy'):
        if field in values and type(values[field]) is not bool:
            raise DomainError(422, f'Giá trị {field} cần là true hoặc false.')
    if 'monitor_interval_seconds' in values and type(values['monitor_interval_seconds']) is not int:
        raise DomainError(422, 'Chu kỳ theo dõi cần là số nguyên.')
    for field in ('automation', 'actions', 'handoff_routes'):
        if field in values and not isinstance(values[field], dict):
            raise DomainError(422, f'Giá trị {field} cần là object JSON.')
        if field in values and _redact_payload(values[field]) != values[field]:
            raise DomainError(422, f'Giá trị {field} chứa dữ liệu giống credential.')

    appointments = values.pop('appointments', {})
    if not isinstance(appointments, dict) or set(appointments) - set(WORKERS):
        raise DomainError(422, 'Appointments cần là object theo mã DW.')
    for assignment in appointments.values():
        if (not isinstance(assignment, dict) or set(assignment) - APPOINTMENT_FIELDS - {'sla_hours'}
                or any(not isinstance(assignment.get(key), str) or not assignment[key].strip()
                       or len(assignment[key]) > 100 for key in APPOINTMENT_FIELDS)):
            raise DomainError(422, 'Bổ nhiệm cần đủ người phụ trách và Validator dự phòng.')
        sla = assignment.get('sla_hours', 4)
        if type(sla) not in (int, float) or not 0.1 <= sla <= 168:
            raise DomainError(422, 'SLA cần nằm trong khoảng 0.1 tới 168 giờ.')

    with store.configuration():
        if project_id:
            previous = store.project(project_id, actor)
            for field in ('automation', 'actions'):
                if field in values:
                    values[field] = {**previous[field], **values[field]}
            updates = {'name': redact(previous['name']), 'repo': previous['repo'],
                       'framework_notes': redact(previous['framework_notes']), 'auto_sync': previous['auto_sync']}
            result = store.update_project(actor, project_id, {**updates, **values})
        else:
            result = store.create_project(actor, values)
        current = {worker['id']: worker for worker in store.workers(actor, result['id'])}
        for worker_id, assignment in appointments.items():
            worker = current[worker_id]
            if worker['state'] == 'draft' or any(worker[key] != value for key, value in assignment.items()):
                store.commission(actor, result['id'], worker_id,
                                 {'sla_hours': worker.get('sla_hours', 4), **assignment})
    return result


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir')
    parser.add_argument('--actor', required=True, help='Account ID for the operation.')
    parser.add_argument('--token-file', help='File containing the account token. DW_OPERATOR_TOKEN is also accepted.')
    sub = parser.add_subparsers(dest='command', required=True)

    email = sub.add_parser('set-email')
    email.add_argument('--user', required=True)
    email.add_argument('--email', required=True)
    github = sub.add_parser('set-github-login')
    github.add_argument('--user', required=True)
    github.add_argument('--login', required=True)
    project = sub.add_parser('configure-project')
    project.add_argument('--file', required=True)
    for name in ('status', 'cases', 'receipts'):
        command = sub.add_parser(name)
        command.add_argument('--project')

    case = sub.add_parser('case')
    case.add_argument('action', choices=('show', 'verify', 'reopen'))
    case.add_argument('--id', required=True)
    case.add_argument('--note', default='')
    case.add_argument('--evidence', action='append', default=[])
    receipt = sub.add_parser('receipt')
    receipt.add_argument('--id', required=True)
    receipt.add_argument('--action', choices=('accept', 'complete', 'revise'), required=True)
    receipt.add_argument('--note', default='')
    job = sub.add_parser('job')
    job.add_argument('--id', required=True)
    review = sub.add_parser('review')
    review.add_argument('--job', required=True)
    review.add_argument('--artifact', required=True)
    review.add_argument('--decision', choices=('approve', 'revise', 'reject'), required=True)
    review.add_argument('--note', default='')
    for name in ('complete-job', 'retry-job'):
        command = sub.add_parser(name)
        command.add_argument('--id', required=True)
        command.add_argument('--note', default='')
    mail = sub.add_parser('mail')
    mail.add_argument('action', choices=('status', 'retry', 'reconcile'))
    mail.add_argument('--id')
    mail.add_argument('--note', default='')
    mail.add_argument('--confirmed-not-sent', action='store_true')
    return parser


def operate(store, actor, args):
    note = redact(getattr(args, 'note', ''))
    if args.command == 'set-email':
        store.set_email(actor, args.user, args.email)
        return {'user': args.user, 'email_configured': bool(args.email.strip())}
    if args.command == 'set-github-login':
        store.set_github_login(actor, args.user, args.login)
        return {'user': args.user, 'github_login': args.login.strip(' \t').casefold()}
    if args.command == 'configure-project':
        return configure_project(store, actor, args.file)
    if args.command == 'job':
        result = store.detail(actor, args.id)
        result['job'].pop('claim_token', None)
        return result
    if args.command == 'review':
        store.review(actor, args.job, args.artifact, args.decision, note, 0)
        return {'ok': True}
    if args.command == 'complete-job':
        store.complete(actor, args.id, note, 0)
        return {'ok': True}

    runtime = Runtime(store)
    if args.command == 'status':
        projects = store.projects(actor)
        mail_actor = actor
        if args.project:
            store.project(args.project, actor)
            projects = [project for project in projects if project['id'] == args.project]
            mail_actor = {**actor, 'projects': [args.project]}
        return {'mode': 'headless',
                'projects': [{key: project[key] for key in ('id', 'name', 'repo', 'last_error')}
                             for project in projects],
                'cases': runtime.cases.list(actor, args.project),
                'mail': runtime.notifications.status(mail_actor)}
    if args.command == 'cases':
        return runtime.cases.list(actor, args.project)
    if args.command == 'case':
        if args.action == 'verify':
            runtime.cases.verify(actor, args.id, note, [redact(evidence) for evidence in args.evidence])
        if args.action == 'reopen':
            runtime.cases.reopen(actor, args.id, note)
        return runtime.cases.detail(actor, args.id)
    if args.command == 'receipts':
        return runtime.autonomy.team.receipts(actor, project_id=args.project)
    if args.command == 'receipt':
        runtime.autonomy.team.receipt_action(actor, args.id, args.action, note)
        return {'ok': True}
    if args.command == 'retry-job':
        runtime.automation.prepare_retry(actor, args.id, note)
        if not runtime.autonomy.resume_confirmed(actor, args.id, note):
            store.retry(actor, args.id, note)
        return {'ok': True}
    if args.action in ('retry', 'reconcile'):
        if not args.id:
            raise DomainError(422, 'Cần --id mail.')
        if args.action == 'reconcile':
            runtime.notifications.reconcile(actor, args.id, note)
        else:
            runtime.notifications.retry(actor, args.id, note, confirmed_not_sent=args.confirmed_not_sent)
    return runtime.notifications.status(actor)


def main(argv=None):
    use_utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        load_environment()
        path = data_directory(args.data_dir) / 'digital-worker.sqlite3'
        if not path.is_file():
            raise DomainError(404, 'Chưa thấy dữ liệu Digital Worker. Kiểm tra --data-dir và khởi động service.')
        store = ProjectConfigurationStore(path)
        actor = authenticate(store, args)
        result = operate(store, actor, args)
        print(json.dumps(_redact_payload(result), ensure_ascii=False))
        return 0
    except DomainError as error:
        print(redact(error.detail), file=sys.stderr)
    except (ValueError, OSError, TypeError, KeyError, sqlite3.Error):
        print('Cấu hình hoặc tham số không hợp lệ. Kiểm tra file và quyền tài khoản.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
