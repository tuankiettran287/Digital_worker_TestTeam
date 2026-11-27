"""Transactional work, review and identity storage for the local pilot."""

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.roles import WORKERS
from app.automation_policy import automation_policy
from app.actions_policy import actions_policy
from app import passwords
from app.private_files import create_private_file


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def uid():
    return secrets.token_hex(10)


class DomainError(Exception):
    def __init__(self, status, detail):
        self.status = status
        self.detail = detail
        super().__init__(detail)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL,
                    roles TEXT NOT NULL, projects TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, repo TEXT NOT NULL DEFAULT '',
                    framework_notes TEXT NOT NULL DEFAULT '', auto_sync INTEGER NOT NULL DEFAULT 0,
                    last_sync TEXT, last_error TEXT, created_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS workers (
                    project_id TEXT NOT NULL, id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
                    version INTEGER NOT NULL DEFAULT 0, business_owner TEXT, work_assigner TEXT,
                    validator TEXT, backup_validator TEXT, technical_owner TEXT,
                    sla_hours REAL NOT NULL DEFAULT 4, PRIMARY KEY(project_id,id));
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, worker_id TEXT NOT NULL,
                    title TEXT NOT NULL, status TEXT NOT NULL, source_kind TEXT NOT NULL,
                    source_key TEXT NOT NULL, source_version TEXT NOT NULL, source_fingerprint TEXT NOT NULL, source_url TEXT NOT NULL,
                    input TEXT NOT NULL, validator TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    role_version INTEGER NOT NULL, claim_token TEXT, error TEXT NOT NULL DEFAULT '',
                    feedback TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    due_at TEXT, review_minutes REAL NOT NULL DEFAULT 0, escalated INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(project_id,worker_id,source_kind,source_key,source_version));
                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, version INTEGER NOT NULL,
                    result TEXT NOT NULL, decision TEXT, created_at TEXT NOT NULL, context TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(job_id,version));
                CREATE TABLE IF NOT EXISTS reviews (
                    id TEXT PRIMARY KEY, artifact_id TEXT UNIQUE NOT NULL, job_id TEXT NOT NULL,
                    reviewer TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL,
                    minutes REAL NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, job_id TEXT,
                    actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status,created_at);
                CREATE INDEX IF NOT EXISTS jobs_project ON jobs(project_id,updated_at);
            ''')
            project_columns = {row['name'] for row in db.execute('PRAGMA table_info(projects)')}
            if 'version' not in project_columns:
                db.execute('ALTER TABLE projects ADD COLUMN version INTEGER NOT NULL DEFAULT 1')
            job_columns = {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}
            if 'source_fingerprint' not in job_columns:
                db.execute("ALTER TABLE jobs ADD COLUMN source_fingerprint TEXT NOT NULL DEFAULT ''")
                db.execute('UPDATE jobs SET source_fingerprint=source_version')
            artifact_columns = {row['name'] for row in db.execute('PRAGMA table_info(artifacts)')}
            if 'context' not in artifact_columns:
                db.execute("ALTER TABLE artifacts ADD COLUMN context TEXT NOT NULL DEFAULT '{}'")
            additions = {
                'framework_profile': "TEXT NOT NULL DEFAULT '{}'",
                'github_mode': "TEXT NOT NULL DEFAULT 'read_only'",
                'bug_autopublish': 'INTEGER NOT NULL DEFAULT 1',
                'bug_handoff_kind': "TEXT NOT NULL DEFAULT 'dw'",
                'bug_handoff_target': "TEXT NOT NULL DEFAULT 'DW-L01'",
                'monitor_interval_seconds': 'INTEGER NOT NULL DEFAULT 60',
                'autonomy_started_at': "TEXT NOT NULL DEFAULT ''",
                'baseline_repo': "TEXT NOT NULL DEFAULT ''",
                'last_successful_sync': 'TEXT',
                'team_autonomy': 'INTEGER NOT NULL DEFAULT 1',
                'handoff_routes': "TEXT NOT NULL DEFAULT '{}'",
                'automation': "TEXT NOT NULL DEFAULT '{}'",
                'review_policy_version': 'INTEGER NOT NULL DEFAULT 1',
                'actions': "TEXT NOT NULL DEFAULT '{}'",
            }
            for key, definition in additions.items():
                if key not in project_columns:
                    db.execute(f'ALTER TABLE projects ADD COLUMN {key} {definition}')
            db.execute("UPDATE projects SET autonomy_started_at=? WHERE autonomy_started_at=''", (now(),))
            for key, definition in {'retry_at': 'TEXT', 'auto_failures': 'INTEGER NOT NULL DEFAULT 0'}.items():
                if key not in job_columns:
                    db.execute(f'ALTER TABLE jobs ADD COLUMN {key} {definition}')
            db.execute('CREATE TABLE IF NOT EXISTS notification_reads(user_id TEXT NOT NULL,event_id INTEGER NOT NULL,PRIMARY KEY(user_id,event_id))')
            if 'email' not in {r['name'] for r in db.execute('PRAGMA table_info(users)')}:
                db.execute("ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''")
            if 'github_login' not in {r['name'] for r in db.execute('PRAGMA table_info(users)')}:
                db.execute("ALTER TABLE users ADD COLUMN github_login TEXT NOT NULL DEFAULT ''")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_github_login ON users(github_login COLLATE NOCASE) WHERE github_login!=''")
            user_columns = {row['name'] for row in db.execute('PRAGMA table_info(users)')}
            for key in ('username', 'username_key', 'password_hash'):
                if key not in user_columns:
                    db.execute(f"ALTER TABLE users ADD COLUMN {key} TEXT NOT NULL DEFAULT ''")
            used_names = {row[0] for row in db.execute("SELECT username_key FROM users WHERE username_key!=''")}
            for row in db.execute("SELECT id FROM users WHERE username_key='' ORDER BY id").fetchall():
                try:
                    candidate = row['id']
                    key = passwords.username_key(candidate)
                except ValueError:
                    candidate = 'user-' + digest(row['id'])[:16]
                    key = candidate
                while key in used_names:
                    candidate = candidate[:46] + '-' + digest(row['id'] + candidate)[:16]
                    key = candidate.casefold()
                db.execute('UPDATE users SET username=?,username_key=? WHERE id=?', (candidate, key, row['id']))
                used_names.add(key)
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_username_key ON users(username_key)')
            db.execute('''CREATE TABLE IF NOT EXISTS login_attempts(
                key TEXT PRIMARY KEY, failures INTEGER NOT NULL, expires_at REAL NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS login_attempts_expiry ON login_attempts(expires_at)')
            for worker_id in WORKERS:
                db.execute('INSERT OR IGNORE INTO workers(project_id,id) SELECT id,? FROM projects',(worker_id,))

    @contextmanager
    def transaction(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('BEGIN IMMEDIATE')
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def unpack(row):
        if row is None:
            raise DomainError(404, 'Không tìm thấy bản ghi.')
        item = dict(row)
        for key in ('input', 'result', 'roles', 'projects', 'detail', 'context', 'handoff_routes', 'automation','actions','framework_profile'):
            if key in item:
                item[key] = json.loads(item[key])
        if 'automation' in item:
            item['automation']=automation_policy(item['automation'])
        if 'actions' in item:
            item['actions']=actions_policy(item['actions'])
        for key in ('auto_sync', 'bug_autopublish', 'team_autonomy'):
            if key in item:
                item[key] = bool(item[key])
        return item

    @staticmethod
    def authorize(actor, project_id, roles=()):
        if '*' not in actor['projects'] and project_id not in actor['projects']:
            raise DomainError(403, 'Bạn chưa được gán vào dự án này.')
        if roles and not set(roles).intersection(actor['roles']):
            raise DomainError(403, 'Vai trò hiện tại chưa được phép thực hiện thao tác này.')

    def audit(self, db, project_id, job_id, actor, action, detail=None):
        db.execute('INSERT INTO audit(project_id,job_id,actor,action,detail,created_at) VALUES(?,?,?,?,?,?)',
                   (project_id, job_id, actor, action, json.dumps(detail or {}, ensure_ascii=False), now()))

    def add_user(self, user_id, name, roles, projects, token, username=None):
        if not roles or not set(roles).issubset({'owner', 'assigner', 'validator', 'technical'}):
            raise DomainError(422, 'Vai trò không hợp lệ.')
        username = user_id if username is None else username
        try:
            key = passwords.username_key(username)
        except ValueError as error:
            raise DomainError(422, str(error)) from None
        try:
            with self.transaction() as db:
                db.execute('INSERT INTO users(id,name,token_hash,roles,projects,username,username_key) VALUES(?,?,?,?,?,?,?)',
                           (user_id, name, digest(token), json.dumps(roles), json.dumps(projects), username, key))
        except sqlite3.IntegrityError:
            raise DomainError(409, 'Tài khoản hoặc tên đăng nhập đã tồn tại.') from None

    def set_email(self, actor, user_id, address):
        if 'owner' not in actor['roles'] or '*' not in actor['projects']:
            raise DomainError(403,'Chỉ admin có phạm vi toàn hệ thống được đổi địa chỉ nhận mail của tài khoản.')
        from app.mail_transport import validate_email
        try:
            address=validate_email(address) if address.strip(' \t') else ''
        except (ValueError,AttributeError):
            raise DomainError(422,'Email không hợp lệ.') from None
        with self.transaction() as db:
            if not db.execute('UPDATE users SET email=? WHERE id=?',(address,user_id)).rowcount:
                raise DomainError(404,'Không tìm thấy tài khoản.')

    def set_github_login(self, actor, user_id, login):
        if 'owner' not in actor['roles'] or '*' not in actor['projects']:
            raise DomainError(403, 'Chỉ admin toàn hệ thống được liên kết tài khoản GitHub.')
        from app.connectors import GitHubClient
        try:
            login = login.strip(' \t')
            if login:
                GitHubClient.validate_login(login)
        except (AttributeError, ValueError):
            raise DomainError(422, 'GitHub username không hợp lệ.') from None
        try:
            with self.transaction() as db:
                if not db.execute('UPDATE users SET github_login=? WHERE id=?', (login.casefold(), user_id)).rowcount:
                    raise DomainError(404, 'Không tìm thấy tài khoản.')
        except sqlite3.IntegrityError:
            raise DomainError(409, 'GitHub username đã được liên kết với tài khoản khác.') from None

    def bootstrap(self, data_dir):
        with self.transaction() as db:
            if not db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                token_path = Path(data_dir) / 'bootstrap-token.txt'
                token = secrets.token_urlsafe(32)
                if not create_private_file(token_path, token):
                    token = token_path.read_text(encoding='utf-8')
                    if not 1 <= len(token) <= 300:
                        raise DomainError(500, 'File thông tin khởi tạo không hợp lệ.')
                db.execute('''INSERT INTO users(id,name,token_hash,roles,projects,username,username_key)
                    VALUES(?,?,?,?,?,?,?)''', ('admin', 'Pilot Admin', digest(token),
                    json.dumps(['owner', 'assigner', 'validator', 'technical']), '["*"]', 'admin', 'admin'))
            admin = db.execute("SELECT username,password_hash,roles,projects FROM users WHERE id='admin'").fetchone()
            if not admin or admin['password_hash'] or 'owner' not in json.loads(admin['roles']) or '*' not in json.loads(admin['projects']):
                return
            path = Path(data_dir) / 'bootstrap-login.json'
            credentials = {'username': admin['username'], 'password': secrets.token_urlsafe(24)}
            if not create_private_file(path, json.dumps(credentials, ensure_ascii=False)):
                try:
                    if path.stat().st_size > 2048:
                        raise ValueError
                    credentials = json.loads(path.read_text(encoding='utf-8'))
                    if set(credentials) != {'username', 'password'} or credentials['username'] != admin['username']:
                        raise ValueError
                    passwords.validate_password(credentials['password'])
                except (OSError, ValueError, TypeError):
                    raise DomainError(500, 'File thông tin khởi tạo không hợp lệ.') from None
            db.execute("UPDATE users SET password_hash=? WHERE id='admin'", (passwords.hash_password(credentials['password']),))

    def authenticate(self, token):
        with self.transaction() as db:
            row = db.execute('SELECT id,name,username,roles,projects FROM users WHERE token_hash=?', (digest(token),)).fetchone()
        if not row:
            raise DomainError(401, 'Mã truy cập không hợp lệ.')
        return self.unpack(row)

    def session(self, token):
        with self.transaction() as db:
            row = db.execute('''SELECT u.id,u.name,u.username,u.roles,u.projects FROM sessions s JOIN users u ON u.id=s.user_id
                WHERE s.token_hash=? AND s.expires_at>?''', (digest(token), now())).fetchone()
        if not row:
            raise DomainError(401, 'Đăng nhập để tiếp tục.')
        return self.unpack(row)

    def create_session(self, actor):
        with self.transaction() as db:
            return self._create_session(db, actor['id'])

    @staticmethod
    def _create_session(db, user_id):
        token = secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE expires_at<?', (now(),))
        db.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), user_id, (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()))
        return token

    def token_login(self, token):
        with self.transaction() as db:
            row = db.execute('SELECT id,name,username,roles,projects FROM users WHERE token_hash=?', (digest(token),)).fetchone()
            if not row:
                raise DomainError(401, 'Thông tin đăng nhập không hợp lệ.')
            return self.unpack(row), self._create_session(db, row['id'])

    @staticmethod
    def _login_keys(username, client_key):
        return [('account:' + digest(username.casefold()), 5), ('client:' + digest(client_key), 30)]

    def password_login(self, username, password, client_key=''):
        try:
            key = passwords.username_key(username)
            passwords.validate_password(password)
        except ValueError:
            raise DomainError(422, 'Thông tin đăng nhập không hợp lệ.') from None
        # BEGIN IMMEDIATE serializes verification/issuance with password changes.
        with self.transaction() as db:
            moment = time.time()
            db.execute('DELETE FROM login_attempts WHERE expires_at<=?', (moment,))
            keys = self._login_keys(key, client_key)
            attempts = [db.execute('SELECT failures FROM login_attempts WHERE key=?', (attempt_key,)).fetchone()
                        for attempt_key, _ in keys]
            limited = any(row and row['failures'] >= limit for row, (_, limit) in zip(attempts, keys))
            if limited:
                raise DomainError(429, 'Thử đăng nhập quá nhiều lần. Vui lòng thử lại sau.')
            row = db.execute('SELECT id,name,username,roles,projects,password_hash FROM users WHERE username_key=?', (key,)).fetchone()
            verified = passwords.verify_password(password, row['password_hash'] if row else None)
            if verified:
                db.execute('DELETE FROM login_attempts WHERE key=?', (keys[0][0],))
                actor = {name: row[name] for name in ('id', 'name', 'username', 'roles', 'projects')}
                result = self.unpack(actor), self._create_session(db, row['id'])
            else:
                # Reserve only needed room; never evict this request's counters.
                missing = sum(row is None for row in attempts)
                db.execute('''DELETE FROM login_attempts WHERE key IN (
                    SELECT key FROM login_attempts WHERE key NOT IN (?,?) ORDER BY expires_at,key
                    LIMIT MAX(0,(SELECT COUNT(*) FROM login_attempts)+?-10000))''', (keys[0][0], keys[1][0], missing))
                for attempt_key, _ in keys:
                    db.execute('''INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key)
                        DO UPDATE SET failures=failures+1''', (attempt_key, moment + 900))
                result = None
        # Commit failed attempts before returning a generic failure.
        if result is None:
            raise DomainError(401, 'Thông tin đăng nhập không hợp lệ.')
        return result

    def set_password(self, user_id, password, username=None):
        try:
            encoded = passwords.hash_password(password)
            key = passwords.username_key(username) if username is not None else None
        except ValueError as error:
            raise DomainError(422, str(error)) from None
        try:
            with self.transaction() as db:
                row = db.execute('SELECT username_key FROM users WHERE id=?', (user_id,)).fetchone()
                if not row:
                    raise DomainError(404, 'Không tìm thấy tài khoản.')
                if username is not None:
                    db.execute('UPDATE users SET username=?,username_key=? WHERE id=?', (username, key, user_id))
                db.execute('UPDATE users SET password_hash=? WHERE id=?', (encoded, user_id))
                db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
                for login_key in {row['username_key'], key} - {None}:
                    db.execute('DELETE FROM login_attempts WHERE key=?', ('account:' + digest(login_key),))
        except sqlite3.IntegrityError:
            raise DomainError(409, 'Tên đăng nhập đã được sử dụng.') from None

    def change_password(self, session_token, current_password, new_password):
        try:
            passwords.validate_password(current_password)
            passwords.validate_password(new_password)
        except ValueError as error:
            raise DomainError(422, str(error)) from None
        with self.transaction() as db:
            row = db.execute('''SELECT u.id,u.name,u.username,u.roles,u.projects,u.password_hash
                FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires_at>?''',
                (digest(session_token), now())).fetchone()
            if not row:
                raise DomainError(401, 'Đăng nhập để tiếp tục.')
            if not passwords.verify_password(current_password, row['password_hash']):
                raise DomainError(422, 'Thông tin đăng nhập không hợp lệ.')
            encoded = passwords.hash_password(new_password)
            db.execute('UPDATE users SET password_hash=? WHERE id=?', (encoded, row['id']))
            db.execute('DELETE FROM sessions WHERE user_id=?', (row['id'],))
            actor = {name: row[name] for name in ('id', 'name', 'username', 'roles', 'projects')}
            return self.unpack(actor), self._create_session(db, row['id'])

    def logout(self, token):
        with self.transaction() as db:
            db.execute('DELETE FROM sessions WHERE token_hash=?', (digest(token),))

    def people(self, actor):
        with self.transaction() as db:
            people = [self.unpack(row) for row in db.execute('SELECT id,name,username,roles,projects FROM users ORDER BY name')]
        if '*' in actor['projects']:
            return people
        return [person for person in people if '*' in person['projects'] or set(person['projects']).intersection(actor['projects'])]

    def projects(self, actor):
        with self.transaction() as db:
            values = [self.unpack(row) for row in db.execute('SELECT * FROM projects ORDER BY created_at')]
        return [value for value in values if '*' in actor['projects'] or value['id'] in actor['projects']]

    def project(self, project_id, actor=None):
        if actor:
            self.authorize(actor, project_id)
        with self.transaction() as db:
            return self.unpack(db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone())

    def create_project(self, actor, values):
        if 'owner' not in actor['roles']:
            raise DomainError(403, 'Chỉ Business Owner được tạo dự án.')
        project_id = uid()
        policy = self.project_policy(values)
        with self.transaction() as db:
            db.execute('''INSERT INTO projects(id,name,repo,framework_notes,auto_sync,created_at,bug_autopublish,bug_handoff_kind,bug_handoff_target,monitor_interval_seconds,autonomy_started_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                       (project_id, values['name'], values.get('repo', ''), values.get('framework_notes', ''), int(values.get('auto_sync', True)), now(), int(policy['bug_autopublish']), policy['bug_handoff_kind'], policy['bug_handoff_target'], policy['monitor_interval_seconds'], now()))
            db.executemany('INSERT INTO workers(project_id,id) VALUES(?,?)', [(project_id, worker_id) for worker_id in WORKERS])
            db.execute('UPDATE projects SET team_autonomy=?,handoff_routes=?,github_mode=? WHERE id=?', (int(policy['team_autonomy']),json.dumps(policy['handoff_routes']),policy['github_mode'],project_id))
            db.execute('UPDATE projects SET automation=? WHERE id=?',(json.dumps(policy['automation']),project_id))
            db.execute('UPDATE projects SET actions=? WHERE id=?',(json.dumps(policy['actions']),project_id))
            if '*' not in actor['projects']:
                db.execute('UPDATE users SET projects=? WHERE id=?', (json.dumps([*actor['projects'], project_id]), actor['id']))
                actor['projects'].append(project_id)
            self.validate_recipients(db, project_id, policy['handoff_routes'])
            self.audit(db, project_id, None, actor['id'], 'project_created', values)
        return self.project(project_id)

    @staticmethod
    def project_policy(values, previous=None):
        defaults = {'github_mode': 'read_only', 'bug_autopublish': True, 'bug_handoff_kind':'dw', 'bug_handoff_target':'DW-L01', 'monitor_interval_seconds':60, 'team_autonomy':True, 'handoff_routes':{},'automation':{},'actions':{}}
        policy = {key: values.get(key, (previous or {}).get(key, default)) for key, default in defaults.items()}
        if policy['github_mode'] not in ('read_only', 'read_write'):
            raise DomainError(422, 'Chế độ GitHub cần là read_only hoặc read_write.')
        try:
            policy['automation']=automation_policy(policy['automation'])
            policy['actions']=actions_policy(policy['actions'])
        except ValueError as error:
            raise DomainError(422,str(error)) from error
        if policy['bug_handoff_kind'] == 'dw':
            valid = policy['bug_handoff_target'] in WORKERS and policy['bug_handoff_target'] != 'DW-T02'
        else:
            valid = policy['bug_handoff_kind'] == 'github' and bool(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?', policy['bug_handoff_target']))
        if not valid or not 10 <= policy['monitor_interval_seconds'] <= 3600:
            raise DomainError(422, 'Người nhận bug hoặc chu kỳ theo dõi không hợp lệ.')
        routes = policy['handoff_routes']
        if not isinstance(routes, dict) or set(routes)-set(WORKERS):
            raise DomainError(422, 'Tuyến bàn giao phải dùng mã DW trong đội ngũ.')
        for worker_id, route in routes.items():
            if not isinstance(route,dict) or set(route)!={'kind','target'} or not isinstance(route['target'],str):
                raise DomainError(422, 'Tuyến bàn giao cần loại và người nhận hợp lệ.')
            kind,target = route['kind'],route['target']
            if not (kind=='auto' and target=='' or kind=='dw' and target in WORKERS and target!=worker_id or
                    kind=='github' and re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?',target) or
                    kind=='person' and 0<len(target)<=100):
                raise DomainError(422, 'Người hoặc DW nhận bàn giao không hợp lệ.')
        return policy

    def validate_recipients(self, db, project_id, routes):
        for route in routes.values():
            if route['kind']=='person':
                row = db.execute('SELECT * FROM users WHERE id=?',(route['target'],)).fetchone()
                if not row:
                    raise DomainError(422, 'Người nhận bàn giao chưa có tài khoản nội bộ.')
                self.authorize(self.unpack(row),project_id)

    def update_project(self, actor, project_id, values):
        self.authorize(actor, project_id, ('owner',))
        with self.transaction() as db:
            previous = self.unpack(db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone())
            policy = self.project_policy(values, previous)
            self.validate_recipients(db, project_id, policy['handoff_routes'])
            db.execute('UPDATE projects SET name=?,repo=?,framework_notes=?,auto_sync=?,bug_autopublish=?,bug_handoff_kind=?,bug_handoff_target=?,monitor_interval_seconds=? WHERE id=?',
                       (values['name'], values['repo'], values['framework_notes'], int(values['auto_sync']), int(policy['bug_autopublish']), policy['bug_handoff_kind'], policy['bug_handoff_target'], policy['monitor_interval_seconds'], project_id))
            db.execute('UPDATE projects SET team_autonomy=?,handoff_routes=?,github_mode=? WHERE id=?',(int(policy['team_autonomy']),json.dumps(policy['handoff_routes']),policy['github_mode'],project_id))
            db.execute('UPDATE projects SET automation=? WHERE id=?',(json.dumps(policy['automation']),project_id))
            db.execute('UPDATE projects SET actions=? WHERE id=?',(json.dumps(policy['actions']),project_id))
            route_changed=any(previous['handoff_routes'].get(worker,{'kind':'auto','target':''})!=policy['handoff_routes'].get(worker,{'kind':'auto','target':''}) for worker in WORKERS)
            review_keys={'monitor_reviews','reviewers'}
            execution_changed={key:value for key,value in previous['automation'].items() if key not in review_keys}!={key:value for key,value in policy['automation'].items() if key not in review_keys}
            if any(previous['automation'][key]!=policy['automation'][key] for key in review_keys):
                db.execute('UPDATE projects SET review_policy_version=review_policy_version+1 WHERE id=?',(project_id,))
            changed = previous['repo'] != values['repo'] or previous['framework_notes'] != values['framework_notes'] or route_changed or execution_changed or any(policy[key] != previous[key] for key in ('github_mode','bug_autopublish','bug_handoff_kind','bug_handoff_target','team_autonomy'))
            if previous['repo'] != values['repo'] or any(previous['automation'][key] != policy['automation'][key] for key in ('base_branch','workdir')):
                db.execute("UPDATE projects SET framework_profile='{}' WHERE id=?", (project_id,))
            if changed:
                db.execute('UPDATE projects SET version=version+1 WHERE id=?', (project_id,))
                db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE project_id=? AND status NOT IN ('completed','rejected','cancelled','superseded')", (now(), project_id))
            if previous['repo'] != values['repo']:
                db.execute("UPDATE projects SET autonomy_started_at=?,baseline_repo='',last_successful_sync=NULL WHERE id=?", (now(), project_id))
            self.audit(db, project_id, None, actor['id'], 'project_updated', values)
        return self.project(project_id)

    def workers(self, actor, project_id):
        self.authorize(actor, project_id)
        with self.transaction() as db:
            rows = db.execute('SELECT * FROM workers WHERE project_id=?', (project_id,)).fetchall()
            names = {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='employees'").fetchone():
                names = {row['id']: row['name'] for row in db.execute('SELECT id,name FROM employees')}
        return [{**WORKERS[row['id']], **dict(row), 'employee_id': row['id'], 'employee_name': names.get(row['id'], row['id'])} for row in rows]

    def commission(self, actor, project_id, worker_id, values):
        self.authorize(actor, project_id, ('owner',))
        requirements = {'business_owner': 'owner', 'work_assigner': 'assigner', 'validator': 'validator', 'backup_validator': 'validator', 'technical_owner': 'technical'}
        if worker_id not in WORKERS or any(not values.get(key) for key in requirements):
            raise DomainError(422, 'Cần đủ người giữ bốn trách nhiệm và Validator dự phòng.')
        with self.transaction() as db:
            for key, role in requirements.items():
                person = self.unpack(db.execute('SELECT id,roles,projects FROM users WHERE id=?', (values[key],)).fetchone())
                self.authorize(person, project_id, (role,))
            current = self.unpack(db.execute('SELECT * FROM workers WHERE project_id=? AND id=?', (project_id, worker_id)).fetchone())
            if current['state'] != 'draft':
                db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE project_id=? AND worker_id=? AND status NOT IN ('completed','rejected','cancelled','superseded')", (now(), project_id, worker_id))
            db.execute('''UPDATE workers SET state='active',version=version+1,business_owner=?,work_assigner=?,validator=?,backup_validator=?,technical_owner=?,sla_hours=? WHERE project_id=? AND id=?''',
                       (*[values[key] for key in requirements], values.get('sla_hours', 4), project_id, worker_id))
            self.audit(db, project_id, None, actor['id'], 'worker_commissioned', {'worker_id': worker_id, **values})
        return next(value for value in self.workers(actor, project_id) if value['id'] == worker_id)

    def worker_state(self, actor, project_id, worker_id, state):
        self.authorize(actor, project_id, ('owner', 'technical'))
        if state not in ('active', 'paused'):
            raise DomainError(422, 'Trạng thái DW không hợp lệ.')
        with self.transaction() as db:
            worker = self.unpack(db.execute('SELECT * FROM workers WHERE project_id=? AND id=?', (project_id, worker_id)).fetchone())
            if worker['state'] == 'draft':
                raise DomainError(409, 'Bổ nhiệm DW trước khi kích hoạt.')
            db.execute('UPDATE workers SET state=? WHERE project_id=? AND id=?', (state, project_id, worker_id))
            if state == 'paused':
                db.execute("UPDATE jobs SET status='queued',claim_token=NULL,updated_at=? WHERE project_id=? AND worker_id=? AND status='running'", (now(), project_id, worker_id))
            self.audit(db, project_id, None, actor['id'], 'worker_' + state, {'worker_id': worker_id})

    @staticmethod
    def check_binding(db, project_id, expected_version):
        if expected_version is not None:
            project = db.execute('SELECT version FROM projects WHERE id=?', (project_id,)).fetchone()
            if not project or project['version'] != expected_version:
                raise DomainError(409, 'Cấu hình dự án đã thay đổi trong khi đồng bộ. Chạy đồng bộ lại.')

    def enqueue(self, project_id, worker_id, title, payload, source_kind, source_key, source_version, source_url, actor_id, expected_version=None, expected_worker_version=None):
        with self.transaction() as db:
            return self.enqueue_in_transaction(db, project_id, worker_id, title, payload, source_kind, source_key, source_version, source_url, actor_id, expected_version, expected_worker_version)

    def enqueue_in_transaction(self, db, project_id, worker_id, title, payload, source_kind, source_key, source_version, source_url, actor_id, expected_version=None, expected_worker_version=None):
        self.check_binding(db, project_id, expected_version)
        binding=db.execute('SELECT version,repo,autonomy_started_at FROM projects WHERE id=?',(project_id,)).fetchone()
        payload = {**payload,'project_version':binding['version'],'project_repo':binding['repo'],'project_binding_started':binding['autonomy_started_at']}
        worker = self.unpack(db.execute('SELECT * FROM workers WHERE project_id=? AND id=?', (project_id, worker_id)).fetchone())
        if expected_worker_version is not None and worker['version'] != expected_worker_version:
            raise DomainError(409, 'Hồ sơ DW đã thay đổi trong khi đồng bộ. Chạy đồng bộ lại.')
        if worker['state'] != 'active':
            raise DomainError(409, 'DW cần được bổ nhiệm và kích hoạt trước khi nhận việc.')
        existing = db.execute('SELECT * FROM jobs WHERE project_id=? AND worker_id=? AND source_kind=? AND source_key=? ORDER BY created_at DESC LIMIT 1', (project_id, worker_id, source_kind, source_key)).fetchone()
        if existing and existing['source_fingerprint'] == source_version and existing['status'] != 'superseded':
            return self.unpack(existing)
        fingerprint = source_version
        source_version += ':' + uid()
        db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE project_id=? AND worker_id=? AND source_kind=? AND source_key=? AND status NOT IN ('completed','rejected','cancelled','superseded')", (now(), project_id, worker_id, source_kind, source_key))
        job_id = uid()
        db.execute('''INSERT INTO jobs(id,project_id,worker_id,title,status,source_kind,source_key,source_version,source_fingerprint,source_url,input,validator,role_version,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (job_id, project_id, worker_id, title, 'queued', source_kind, source_key, source_version, fingerprint, source_url, json.dumps(payload, ensure_ascii=False), worker['validator'], worker['version'], now(), now()))
        self.audit(db, project_id, job_id, actor_id, 'work_received', {'source_kind': source_kind, 'source_key': source_key, 'source_version': source_version})
        return self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())

    def invalidate_changed_source(self, project_id, worker_id, source_key, fingerprint, expected_version):
        with self.transaction() as db:
            self.check_binding(db, project_id, expected_version)
            rows = db.execute("SELECT id FROM jobs WHERE project_id=? AND worker_id=? AND source_kind='github' AND source_key=? AND source_fingerprint!=? AND status NOT IN ('completed','rejected','cancelled','superseded')", (project_id, worker_id, source_key, fingerprint)).fetchall()
            for job in rows:
                db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE id=?", (now(), job['id']))
                self.audit(db, project_id, job['id'], 'github-sync', 'source_snapshot_changed')

    def reconcile_sources(self, project_id, observed, expected_version):
        with self.transaction() as db:
            self.check_binding(db, project_id, expected_version)
            rows = db.execute("SELECT id,worker_id,source_key FROM jobs WHERE project_id=? AND source_kind='github' AND status NOT IN ('completed','rejected','cancelled','superseded')", (project_id,)).fetchall()
            for job in rows:
                if (job['worker_id'], job['source_key']) not in observed:
                    db.execute("UPDATE jobs SET status='superseded',claim_token=NULL,updated_at=? WHERE id=?", (now(), job['id']))
                    self.audit(db, project_id, job['id'], 'github-sync', 'source_routing_removed')

    def claim_valid(self, job_id, claim_token):
        with self.transaction() as db:
            return bool(db.execute("""SELECT 1 FROM jobs j JOIN workers w ON w.project_id=j.project_id AND w.id=j.worker_id JOIN projects p ON p.id=j.project_id
                WHERE j.id=? AND j.claim_token=? AND j.status='running' AND w.state='active' AND w.version=j.role_version
                AND (COALESCE(json_extract(j.input,'$.autonomy.background_only'),0)=0 OR p.auto_sync=1)
                AND (json_extract(j.input,'$.ci_source') IS NULL OR COALESCE(json_extract(p.actions,'$.enabled'),1)=1)""", (job_id, claim_token)).fetchone())

    def capture_context(self, job_id, claim_token, context):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=? AND claim_token=? AND status='running'", (job_id, claim_token)).fetchone()
            if not row:
                raise DomainError(409, 'Phân công đã thay đổi trước khi bắt đầu công việc.')
            payload = json.loads(row['input'])
            payload['employee_context'] = context
            db.execute('UPDATE jobs SET input=? WHERE id=?', (json.dumps(payload, ensure_ascii=False), job_id))
            return payload

    def release(self, job_id, claim_token):
        with self.transaction() as db:
            db.execute("UPDATE jobs SET status='queued',claim_token=NULL,updated_at=? WHERE id=? AND status='running' AND claim_token=?", (now(), job_id, claim_token))

    def jobs(self, actor, project_id):
        self.authorize(actor, project_id)
        with self.transaction() as db:
            return [self.unpack(row) for row in db.execute('SELECT * FROM jobs WHERE project_id=? ORDER BY created_at DESC', (project_id,))]

    def detail(self, actor, job_id):
        with self.transaction() as db:
            job = self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
            self.authorize(actor, job['project_id'])
            artifacts = [self.unpack(row) for row in db.execute('SELECT * FROM artifacts WHERE job_id=? ORDER BY version', (job_id,))]
            audit = [self.unpack(row) for row in db.execute('SELECT * FROM audit WHERE job_id=? ORDER BY id', (job_id,))]
        return {'job': job, 'artifacts': artifacts, 'audit': audit}

    def claim(self):
        with self.transaction() as db:
            row = db.execute("""SELECT j.*,w.sla_hours FROM jobs j JOIN workers w ON w.project_id=j.project_id AND w.id=j.worker_id JOIN projects p ON p.id=j.project_id
                WHERE j.status='queued' AND w.state='active' AND j.role_version=w.version AND (j.retry_at IS NULL OR j.retry_at<=?)
                AND (COALESCE(json_extract(j.input,'$.autonomy.background_only'),0)=0 OR p.auto_sync=1)
                AND (json_extract(j.input,'$.ci_source') IS NULL OR COALESCE(json_extract(p.actions,'$.enabled'),1)=1)
                ORDER BY j.created_at LIMIT 1""", (now(),)).fetchone()
            if not row:
                return None
            job = self.unpack(row)
            token = uid()
            db.execute("UPDATE jobs SET status='running',claim_token=?,attempts=attempts+1,updated_at=?,error='' WHERE id=?", (token, now(), job['id']))
            self.audit(db, job['project_id'], job['id'], job['worker_id'], 'work_started')
            return {**job, 'status': 'running', 'claim_token': token, 'attempts': job['attempts'] + 1}

    def finish(self, job_id, claim_token, result):
        with self.transaction() as db:
            row = db.execute("""SELECT j.*,w.state AS worker_state,w.sla_hours FROM jobs j JOIN workers w
                ON w.project_id=j.project_id AND w.id=j.worker_id WHERE j.id=?""", (job_id,)).fetchone()
            job = self.unpack(row)
            if job['status'] != 'running' or job['claim_token'] != claim_token or job['worker_state'] != 'active':
                return False
            version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM artifacts WHERE job_id=?', (job_id,)).fetchone()[0]
            db.execute('INSERT INTO artifacts(id,job_id,version,result,decision,created_at,context) VALUES(?,?,?,?,?,?,?)',
                       (uid(), job_id, version, json.dumps(result, ensure_ascii=False), None, now(), json.dumps(job['input'].get('employee_context', {}), ensure_ascii=False)))
            status = 'needs_input' if result['missing_information'] else 'awaiting_review'
            due = (datetime.now(timezone.utc) + timedelta(hours=job['sla_hours'])).isoformat()
            db.execute('UPDATE jobs SET status=?,claim_token=NULL,updated_at=?,due_at=?,escalated=0,auto_failures=0,retry_at=NULL WHERE id=?', (status, now(), due, job_id))
            self.audit(db, job['project_id'], job_id, job['worker_id'], 'draft_created', {'version': version, 'status': status, 'missing_information':result['missing_information']})
            return True

    def fail(self, job_id, claim_token, message):
        with self.transaction() as db:
            job = self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
            if job['status'] != 'running' or job['claim_token'] != claim_token:
                return
            failures = job['auto_failures'] + 1
            automatic = job['input'].get('autonomy', {}).get('background_only', False)
            retry_at = (datetime.now(timezone.utc) + timedelta(seconds=30 * 4 ** (failures - 1))).isoformat() if automatic and failures < 3 else None
            status = 'queued' if retry_at else 'exception'
            db.execute('UPDATE jobs SET status=?,claim_token=NULL,error=?,updated_at=?,auto_failures=?,retry_at=? WHERE id=?', (status, message[:1000], now(), failures, retry_at, job_id))
            self.audit(db, job['project_id'], job_id, job['worker_id'], 'work_exception', {'error': message[:1000]})

    def recover_interrupted(self):
        with self.transaction() as db:
            jobs = db.execute("SELECT * FROM jobs WHERE status='running'").fetchall()
            for job in jobs:
                db.execute("UPDATE jobs SET status='queued',claim_token=NULL,updated_at=? WHERE id=?", (now(), job['id']))
                self.audit(db, job['project_id'], job['id'], 'runtime', 'work_recovered')
            return len(jobs)

    def review(self, actor, job_id, artifact_id, decision, reason, minutes):
        if decision not in ('approve', 'revise', 'reject') or minutes < 0 or (decision != 'approve' and not reason.strip()):
            raise DomainError(422, 'Cần quyết định hợp lệ, thời gian không âm và lý do sửa hoặc từ chối.')
        with self.transaction() as db:
            job = self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
            self.authorize(actor, job['project_id'], ('validator',))
            if actor['id'] != job['validator']:
                raise DomainError(403, 'Chỉ Validator được phân công cho ca này có quyền duyệt.')
            artifact = db.execute('SELECT * FROM artifacts WHERE job_id=? ORDER BY version DESC LIMIT 1', (job_id,)).fetchone()
            if job['status'] != 'awaiting_review' or not artifact or artifact['id'] != artifact_id or artifact['decision']:
                raise DomainError(409, 'Ca hoặc phiên bản đã thay đổi. Tải lại trước khi duyệt.')
            db.execute('INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)', (uid(), artifact_id, job_id, actor['id'], decision, reason, minutes, now()))
            db.execute('UPDATE artifacts SET decision=? WHERE id=?', (decision, artifact_id))
            status = {'approve': 'approved', 'revise': 'queued', 'reject': 'rejected'}[decision]
            feedback = reason if decision == 'revise' else job['feedback']
            if decision=='revise':
                payload=job['input']
                payload.setdefault('autonomy',{}).pop('pr_review_feedback_id',None)
                db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(payload,ensure_ascii=False),job_id))
            db.execute('UPDATE jobs SET status=?,feedback=?,updated_at=?,review_minutes=review_minutes+?,due_at=NULL WHERE id=?', (status, feedback, now(), minutes, job_id))
            self.audit(db, job['project_id'], job_id, actor['id'], 'review_' + decision, {'artifact_id': artifact_id, 'reason': reason, 'minutes': minutes})

    def complete(self, actor, job_id, note, minutes):
        if not note.strip() or minutes < 0:
            raise DomainError(422, 'Ghi xác nhận bàn giao và thời gian thực hiện không âm.')
        with self.transaction() as db:
            job = self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
            self.authorize(actor, job['project_id'])
            if not set(actor['roles']).intersection({'owner', 'assigner'}) and actor['id'] != job['validator']:
                raise DomainError(403, 'Bạn chưa có quyền xác nhận bàn giao.')
            if job['status'] != 'approved':
                raise DomainError(409, 'Cần duyệt phiên bản hiện tại trước khi bàn giao.')
            db.execute("UPDATE jobs SET status='completed',updated_at=?,review_minutes=review_minutes+? WHERE id=?", (now(), minutes, job_id))
            self.audit(db, job['project_id'], job_id, actor['id'], 'handoff_completed', {'note': note, 'minutes': minutes})

    def retry(self, actor, job_id, supplement, approved_testcase=None):
        with self.transaction() as db:
            job = self.unpack(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
            self.authorize(actor, job['project_id'], ('owner', 'assigner'))
            if job['source_kind'] == 'meeting_turn':
                raise DomainError(409, 'Lượt phát biểu chỉ được điều phối trong cuộc họp; mở vòng mới để trao đổi tiếp.')
            if job['status'] not in ('needs_input', 'exception'):
                raise DomainError(409, 'Chỉ chạy lại ca chờ bổ sung hoặc có ngoại lệ.')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deliveries'").fetchone():
                columns={r['name'] for r in db.execute('PRAGMA table_info(deliveries)')}
                if 'creation_state' in columns and db.execute("SELECT 1 FROM deliveries WHERE job_id=? AND effect_kind='ci_bug' AND creation_state='posting' AND state NOT IN ('completed','cancelled')",(job_id,)).fetchone():
                    raise DomainError(409,'Cần tiếp tục đối soát thao tác tạo issue CI hiện có; không chạy lại để tạo operation mới.')
            if job['status'] == 'needs_input' and not supplement.strip():
                raise DomainError(422, 'Cần bổ sung thông tin trước khi chạy lại.')
            payload = job['input']
            if payload.get('autonomy',{}).get('publication_conflict'):
                if not supplement.strip():
                    raise DomainError(422, 'Ghi cách đã giải quyết xung đột trên GitHub trước khi chạy lại.')
                payload['autonomy']['publication_resolution'] = {'actor':actor['id'],'note':supplement,'at':now()}
                payload['autonomy']['publication_conflict'] = False
            payload['supplements'] = [*payload.get('supplements', []), supplement]
            if approved_testcase is not None:
                workspace_approval = True
                if job['source_kind'] == 'github':
                    mode = db.execute('SELECT github_mode FROM projects WHERE id=?', (job['project_id'],)).fetchone()['github_mode']
                    workspace_approval = mode == 'read_only'
                    if not workspace_approval and approved_testcase != payload.get('approved_testcase', False):
                        raise DomainError(422, 'Đổi nhãn dw:approved-testcase trên GitHub rồi đồng bộ lại để xác nhận duyệt.')
                if workspace_approval and approved_testcase and (not payload.get('approved_testcase') or not payload.get('testcase_approval')):
                    payload['testcase_approval'] = {'kind': 'work_assigner_confirmation', 'actor_id': actor['id'],
                        'at': now(), 'source_fingerprint': job['source_fingerprint'], 'source_key': job['source_key'],
                        'note': supplement, 'location': 'workspace'}
                elif not approved_testcase:
                    payload.pop('testcase_approval', None)
                payload['approved_testcase'] = approved_testcase
            db.execute("UPDATE jobs SET status='queued',input=?,error='',due_at=NULL,retry_at=NULL,auto_failures=0,updated_at=? WHERE id=?", (json.dumps(payload, ensure_ascii=False), now(), job_id))
            self.audit(db, job['project_id'], job_id, actor['id'], 'work_retried', {'supplement': supplement})

    def escalate_due(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT j.*,w.backup_validator,w.work_assigner,w.sla_hours FROM jobs j JOIN workers w
                ON w.project_id=j.project_id AND w.id=j.worker_id WHERE j.status IN ('awaiting_review','needs_input')
                AND j.due_at<? AND j.escalated<2""", (now(),)).fetchall()
            for row in rows:
                job = dict(row)
                stage = job['escalated'] + 1
                validator = job['backup_validator'] if stage == 1 else job['validator']
                recipient = job['backup_validator'] if stage == 1 else job['work_assigner']
                due = (datetime.now(timezone.utc) + timedelta(hours=job['sla_hours'])).isoformat()
                db.execute('UPDATE jobs SET validator=?,escalated=?,due_at=? WHERE id=?', (validator, stage, due, job['id']))
                self.audit(db, job['project_id'], job['id'], 'runtime', 'review_escalated', {'recipient': recipient, 'stage': stage})

    def metrics(self, actor, project_id):
        jobs = [job for job in self.jobs(actor, project_id) if job['source_kind'] != 'meeting_turn']
        counts = {status: sum(job['status'] == status for job in jobs) for status in ('queued', 'running', 'awaiting_review', 'needs_input', 'completed')}
        with self.transaction() as db:
            first_reviews = db.execute('''SELECT r.decision FROM reviews r JOIN jobs j ON j.id=r.job_id JOIN artifacts a ON a.id=r.artifact_id
                WHERE j.project_id=? AND j.source_kind!='meeting_turn' AND a.version=1''', (project_id,)).fetchall()
        counts.update(total=len(jobs), overdue=sum(job['status'] in ('awaiting_review', 'needs_input') and bool(job['due_at']) and job['due_at'] < now() for job in jobs),
                      review_minutes=round(sum(job['review_minutes'] for job in jobs), 1),
                      accepted_as_is_rate=round(sum(row['decision'] == 'approve' for row in first_reviews) * 100 / len(first_reviews), 1) if first_reviews else None)
        return counts

    def record_sync(self, project_id, error='', expected_version=None):
        with self.transaction() as db:
            self.check_binding(db, project_id, expected_version)
            previous = db.execute('SELECT last_error FROM projects WHERE id=?', (project_id,)).fetchone()
            db.execute('UPDATE projects SET last_sync=?,last_error=? WHERE id=?', (now(), error, project_id))
            if not error:
                db.execute('UPDATE projects SET last_successful_sync=?,baseline_repo=repo WHERE id=?', (now(),project_id))
            if error and previous and previous['last_error'] != error:
                self.audit(db, project_id, None, 'monitor', 'discovery_error', {'message': error})

    def notifications(self, actor):
        titles = {'draft_created':'Có kết quả công việc', 'work_exception':'Cần hỗ trợ xử lý ngoại lệ', 'review_escalated':'Công việc cần phản hồi',
                  'autonomous_handoff_completed':'Đã chuẩn hóa và bàn giao bug', 'delivery_failed':'Bàn giao tự động cần hỗ trợ', 'source_conflict':'Nguồn công việc đã thay đổi',
                  'discovery_error':'Theo dõi dự án cần hỗ trợ', 'delivery_blocked':'Cần cấu hình người nhận bàn giao',
                  'team_handoff_completed':'Đã hoàn tất và bàn giao công việc', 'handoff_accepted':'Đồng nghiệp đã nhận việc', 'handoff_finished':'Đã hoàn tất việc được bàn giao',
                  'handoff_revision_requested':'A01 đã nhận yêu cầu sửa script','automation_pr_created':'A01 đã công bố PR','automation_blocked':'A01 cần bổ sung đầu vào'}
        titles.update(github_review_received='A01 đã nhận review GitHub',github_review_updated='A01 đã sửa theo review GitHub',
                      github_review_withdrawn='Review đã được rút',pr_review_attention='Theo dõi PR cần đối soát',
                      github_pr_approved='Đã nhận review chấp thuận',github_pr_merged='PR đã được merge',github_pr_closed='PR đã đóng')
        with self.transaction() as db:
            rows = db.execute('''SELECT a.*,p.name AS project_name,j.title AS job_title,j.status AS job_status,
                r.event_id AS read_id FROM audit a JOIN projects p ON p.id=a.project_id LEFT JOIN jobs j ON j.id=a.job_id
                LEFT JOIN notification_reads r ON r.event_id=a.id AND r.user_id=? ORDER BY a.id DESC LIMIT 1000''', (actor['id'],)).fetchall()
        items = []
        for row in rows:
            if row['action'] not in titles or ('*' not in actor['projects'] and row['project_id'] not in actor['projects']):
                continue
            detail = json.loads(row['detail'])
            missing = detail.get('missing_information', []) if row['action']=='draft_created' else []
            title = 'DW cần bổ sung thông tin' if missing else titles[row['action']]
            items.append({'id':row['id'], 'job_id':row['job_id'], 'project_id':row['project_id'], 'project_name':row['project_name'], 'title':title,
                          'message':(missing[0] if missing else detail.get('message')) or row['job_title'] or row['project_name'], 'created_at':row['created_at'], 'read':row['read_id'] is not None})
        return {'items':items[:100], 'unread':sum(not item['read'] for item in items)}

    def read_notification(self, actor, event_id):
        with self.transaction() as db:
            row = db.execute('SELECT project_id FROM audit WHERE id=?', (event_id,)).fetchone()
            if not row:
                raise DomainError(404, 'Không tìm thấy thông báo.')
            self.authorize(actor, row['project_id'])
            db.execute('INSERT OR IGNORE INTO notification_reads VALUES(?,?)', (actor['id'], event_id))
