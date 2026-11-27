"""Durable, project-scoped discussion turns; opinions never grant business authority."""

import json
from datetime import date
from typing import Annotated

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.connectors import redact
from app.roles import WORKERS, skill_info
from app.store import DomainError, digest, now, uid


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class MeetingInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Title
    agenda: Text
    participant_ids: list[Identifier] = Field(min_length=1, max_length=7)


class MessageInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Text


class MinutesInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    minutes: str = Field(max_length=30000)
    decisions: list[Title] = Field(default_factory=list, max_length=50)


class ActionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Title
    body: str = Field(default='', max_length=12000)
    assignee_kind: str
    assignee_id: Identifier
    deadline: str = Field(max_length=10)


class ConclusionInput(MinutesInput):
    actions: list[ActionInput] = Field(default_factory=list, max_length=30)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _clean(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    return value


class Meetings:
    MAX_ROUNDS = 3

    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS meetings(
                    id TEXT PRIMARY KEY,project_id TEXT NOT NULL,title TEXT NOT NULL,agenda TEXT NOT NULL,
                    host_id TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'open',current_round INTEGER NOT NULL DEFAULT 0,
                    minutes TEXT NOT NULL DEFAULT '',decisions TEXT NOT NULL DEFAULT '[]',conclusion_hash TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meeting_participants(
                    meeting_id TEXT NOT NULL,worker_id TEXT NOT NULL,position INTEGER NOT NULL,
                    PRIMARY KEY(meeting_id,worker_id),UNIQUE(meeting_id,position));
                CREATE TABLE IF NOT EXISTS meeting_rounds(
                    meeting_id TEXT NOT NULL,number INTEGER NOT NULL,status TEXT NOT NULL,
                    created_at TEXT NOT NULL,completed_at TEXT,started_by TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(meeting_id,number));
                CREATE TABLE IF NOT EXISTS meeting_turns(
                    id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL,round_number INTEGER NOT NULL,
                    worker_id TEXT NOT NULL,position INTEGER NOT NULL,project_version INTEGER NOT NULL,
                    role_version INTEGER NOT NULL,job_id TEXT UNIQUE,status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,completed_at TEXT,
                    UNIQUE(meeting_id,round_number,worker_id));
                CREATE TABLE IF NOT EXISTS meeting_messages(
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,meeting_id TEXT NOT NULL,
                    kind TEXT NOT NULL,author_id TEXT NOT NULL,author_name TEXT NOT NULL,worker_id TEXT,
                    text TEXT NOT NULL,evidence TEXT NOT NULL DEFAULT '[]',round_number INTEGER NOT NULL DEFAULT 0,
                    turn_id TEXT UNIQUE,created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meeting_actions(
                    id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL,position INTEGER NOT NULL,title TEXT NOT NULL,
                    body TEXT NOT NULL,assignee_kind TEXT NOT NULL,assignee_id TEXT NOT NULL,
                    assignee_name TEXT NOT NULL,deadline TEXT NOT NULL,job_id TEXT,status TEXT NOT NULL,
                    confirmed_by TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(meeting_id,position));
                CREATE INDEX IF NOT EXISTS meetings_project ON meetings(project_id,updated_at);
            ''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(meeting_rounds)')}
            if 'started_by' not in columns:
                db.execute("ALTER TABLE meeting_rounds ADD COLUMN started_by TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _can_manage(actor, meeting):
        return actor['id'] == meeting['host_id'] or bool(set(actor['roles']).intersection({'owner', 'assigner'}))

    def _meeting(self, db, actor, identifier, *, manage=False, opened=False):
        meeting = self.store.unpack(db.execute('SELECT * FROM meetings WHERE id=?', (identifier,)).fetchone())
        self.store.authorize(actor, meeting['project_id'])
        if manage and not self._can_manage(actor, meeting):
            raise DomainError(403, 'Chỉ chủ trì hoặc người quản lý/giao việc của dự án được điều hành cuộc họp.')
        if opened and meeting['status'] == 'concluded':
            raise DomainError(409, 'Cuộc họp đã kết thúc.')
        return meeting

    def _summary(self, db, meeting):
        value = dict(meeting)
        value.pop('conclusion_hash', None)
        value['decisions'] = json.loads(value['decisions'])
        value['project_name'] = db.execute('SELECT name FROM projects WHERE id=?', (value['project_id'],)).fetchone()[0]
        host = db.execute('SELECT name FROM users WHERE id=?', (value['host_id'],)).fetchone()
        value['host_name'] = host[0] if host else value['host_id']
        value['participant_count'] = db.execute('SELECT COUNT(*) FROM meeting_participants WHERE meeting_id=?', (value['id'],)).fetchone()[0]
        value['last_message_at'] = db.execute('SELECT MAX(created_at) FROM meeting_messages WHERE meeting_id=?', (value['id'],)).fetchone()[0]
        return _clean(value)

    def list(self, actor, project_id=None):
        if project_id:
            self.store.project(project_id, actor)
        with self.store.transaction() as db:
            rows = db.execute('SELECT * FROM meetings ORDER BY updated_at DESC,id').fetchall()
            return {'items': [self._summary(db, row) for row in rows
                if ('*' in actor['projects'] or row['project_id'] in actor['projects'])
                and (not project_id or row['project_id'] == project_id)]}

    @staticmethod
    def _employee(db, worker_id):
        row = db.execute('SELECT name,mission FROM employees WHERE id=?', (worker_id,)).fetchone()
        return dict(row) if row else {'name': worker_id, 'mission': WORKERS[worker_id]['description']}

    def detail(self, actor, identifier):
        with self.store.transaction() as db:
            meeting = self._meeting(db, actor, identifier)
            self._reconcile_meeting(db, meeting)
            meeting = self._meeting(db, actor, identifier)
            participants = []
            states = {'pending': 'queued', 'queued': 'queued', 'running': 'thinking', 'completed': 'contributed',
                      'failed': 'failed', 'cancelled': 'cancelled'}
            for participant in db.execute('SELECT * FROM meeting_participants WHERE meeting_id=? ORDER BY position', (identifier,)):
                turn = db.execute('''SELECT t.*,j.status AS job_status FROM meeting_turns t LEFT JOIN jobs j ON j.id=t.job_id
                    WHERE t.meeting_id=? AND t.worker_id=? ORDER BY round_number DESC LIMIT 1''', (identifier, participant['worker_id'])).fetchone()
                status = turn['status'] if turn else 'idle'
                if turn and status in ('queued', 'running') and turn['job_status'] == 'running':
                    status = 'running'
                employee = self._employee(db, participant['worker_id'])
                participants.append({'worker_id': participant['worker_id'], 'employee_name': employee['name'],
                    'role_name': WORKERS[participant['worker_id']]['name'], 'state': states.get(status, status),
                    'error': turn['error'] if turn else ''})
            messages = []
            for row in db.execute('SELECT * FROM meeting_messages WHERE meeting_id=? ORDER BY sequence', (identifier,)):
                message = {key: row[key] for key in ('id', 'kind', 'author_id', 'author_name', 'worker_id', 'text', 'round_number', 'created_at')}
                message['evidence'] = json.loads(row['evidence'])
                messages.append(message)
            rounds = [dict(row) for row in db.execute('SELECT * FROM meeting_rounds WHERE meeting_id=? ORDER BY number', (identifier,))]
            actions = []
            for row in db.execute('SELECT * FROM meeting_actions WHERE meeting_id=? ORDER BY position', (identifier,)):
                action = dict(row)
                if action['job_id']:
                    job = db.execute('SELECT status FROM jobs WHERE id=?', (action['job_id'],)).fetchone()
                    action['status'] = job[0] if job else action['status']
                actions.append(action)
            return _clean({'meeting': self._summary(db, meeting), 'participants': participants, 'messages': messages,
                'rounds': rounds, 'actions': actions, 'can_manage': self._can_manage(actor, meeting), 'max_rounds': self.MAX_ROUNDS})

    def create(self, actor, project_id, values):
        values = MeetingInput.model_validate(values).model_dump()
        self.store.authorize(actor, project_id, ('owner', 'assigner'))
        identifier = uid()
        with self.store.transaction() as db:
            self.store.unpack(db.execute('SELECT id FROM projects WHERE id=?', (project_id,)).fetchone())
            workers = values['participant_ids']
            if len(workers) != len(set(workers)):
                raise DomainError(422, 'Mỗi DW chỉ được chọn một lần.')
            for worker in workers:
                self._active_worker(db, project_id, worker)
            moment = now()
            db.execute('''INSERT INTO meetings(id,project_id,title,agenda,host_id,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?)''', (identifier, project_id, redact(values['title']), redact(values['agenda']), actor['id'], moment, moment))
            db.executemany('INSERT INTO meeting_participants VALUES(?,?,?)', [(identifier, worker, position) for position, worker in enumerate(workers)])
            self.store.audit(db, project_id, None, actor['id'], 'meeting_created', {'meeting_id': identifier})
        return self.detail(actor, identifier)

    @staticmethod
    def _active_worker(db, project_id, worker_id):
        row = db.execute('SELECT * FROM workers WHERE project_id=? AND id=?', (project_id, worker_id)).fetchone()
        if not row or worker_id not in WORKERS or row['state'] != 'active':
            raise DomainError(409, 'Chọn DW đang được bổ nhiệm và hoạt động trong đúng dự án.')
        return row

    def message(self, actor, identifier, text):
        text = MessageInput(text=text).text
        with self.store.transaction() as db:
            meeting = self._meeting(db, actor, identifier, opened=True)
            db.execute('''INSERT INTO meeting_messages(id,meeting_id,kind,author_id,author_name,text,round_number,created_at)
                VALUES(?,?,'human',?,?,?,?,?)''', (uid(), identifier, actor['id'], actor['name'], redact(text), meeting['current_round'], now()))
            db.execute('UPDATE meetings SET updated_at=? WHERE id=?', (now(), identifier))
        return self.detail(actor, identifier)

    def start_round(self, actor, identifier):
        with self.store.transaction() as db:
            meeting = self._meeting(db, actor, identifier, manage=True, opened=True)
            self._reconcile_meeting(db, meeting)
            if db.execute("SELECT 1 FROM meeting_rounds WHERE meeting_id=? AND status='running'", (identifier,)).fetchone():
                raise DomainError(409, 'Chờ lượt phát biểu hiện tại hoàn tất trước khi mở vòng mới.')
            if meeting['current_round'] >= self.MAX_ROUNDS:
                raise DomainError(409, 'Đã đạt giới hạn ba vòng trao đổi. Chủ trì cần tổng kết cuộc họp.')
            number = meeting['current_round'] + 1
            project = db.execute('SELECT version FROM projects WHERE id=?', (meeting['project_id'],)).fetchone()
            for participant in db.execute('SELECT * FROM meeting_participants WHERE meeting_id=? ORDER BY position', (identifier,)).fetchall():
                worker = self._active_worker(db, meeting['project_id'], participant['worker_id'])
                db.execute('''INSERT INTO meeting_turns(id,meeting_id,round_number,worker_id,position,project_version,role_version,created_at)
                    VALUES(?,?,?,?,?,?,?,?)''', (uid(), identifier, number, worker['id'], participant['position'], project['version'], worker['version'], now()))
            db.execute("""INSERT INTO meeting_rounds(meeting_id,number,status,created_at,completed_at,started_by)
                VALUES(?,?,'running',?,NULL,?)""", (identifier, number, now(), actor['id']))
            db.execute("UPDATE meetings SET status='round_running',current_round=?,updated_at=? WHERE id=?", (number, now(), identifier))
            self._advance(db, {**meeting, 'current_round': number, 'status': 'round_running'})
            self.store.audit(db, meeting['project_id'], None, actor['id'], 'meeting_round_started', {'meeting_id': identifier, 'round': number})
        return self.detail(actor, identifier)

    def save_minutes(self, actor, identifier, values):
        values = MinutesInput.model_validate(values).model_dump()
        with self.store.transaction() as db:
            self._meeting(db, actor, identifier, manage=True, opened=True)
            db.execute('UPDATE meetings SET minutes=?,decisions=?,updated_at=? WHERE id=?',
                (redact(values['minutes']), _json(_clean(values['decisions'])), now(), identifier))
        return self.detail(actor, identifier)

    def conclude(self, actor, identifier, values):
        values = _clean(ConclusionInput.model_validate(values).model_dump())
        if not values['minutes'].strip():
            raise DomainError(422, 'Chủ trì cần xác nhận biên bản trước khi kết thúc.')
        fingerprint = digest(_json(values))
        with self.store.transaction() as db:
            meeting = self._meeting(db, actor, identifier, manage=True)
            if meeting['status'] == 'concluded':
                if meeting['conclusion_hash'] != fingerprint:
                    raise DomainError(409, 'Biên bản và hành động đã được xác nhận trước đó.')
            else:
                if any(action['assignee_kind'] == 'dw' for action in values['actions']):
                    self.store.authorize(actor, meeting['project_id'], ('owner', 'assigner'))
                for position, action in enumerate(values['actions']):
                    try:
                        if date.fromisoformat(action['deadline']).isoformat() != action['deadline']:
                            raise ValueError
                    except ValueError:
                        raise DomainError(422, 'Mỗi hành động cần hạn theo định dạng YYYY-MM-DD.') from None
                    kind, target = action['assignee_kind'], action['assignee_id']
                    job_id = None
                    action_id = uid()
                    if kind == 'human':
                        person = self.store.unpack(db.execute('SELECT id,name,roles,projects FROM users WHERE id=?', (target,)).fetchone())
                        self.store.authorize(person, meeting['project_id'])
                        name = person['name']
                    elif kind == 'dw':
                        self._active_worker(db, meeting['project_id'], target)
                        name = self._employee(db, target)['name']
                        payload = {'title': action['title'], 'body': action['body'], 'deadline': action['deadline'],
                            'meeting_provenance': {'meeting_id': identifier, 'action_id': action_id, 'confirmed_by': actor['id']}}
                        job = self.store.enqueue_in_transaction(db, meeting['project_id'], target, action['title'], payload,
                            'manual', 'meeting:' + identifier + ':action:' + action_id, fingerprint, '', actor['id'])
                        job_id = job['id']
                    else:
                        raise DomainError(422, 'Hành động cần người hoặc DW chịu trách nhiệm.')
                    db.execute('''INSERT INTO meeting_actions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (action_id, identifier, position, action['title'], action['body'], kind, target, name,
                         action['deadline'], job_id, 'queued' if job_id else 'assigned', actor['id'], now()))
                db.execute("UPDATE meetings SET status='concluded',minutes=?,decisions=?,conclusion_hash=?,updated_at=? WHERE id=?",
                    (values['minutes'], _json(values['decisions']), fingerprint, now(), identifier))
                for turn in db.execute("SELECT * FROM meeting_turns WHERE meeting_id=? AND status IN ('pending','queued','running')", (identifier,)).fetchall():
                    self._cancel_turn(db, turn, 'Chủ trì đã kết thúc cuộc họp.')
                db.execute("UPDATE meeting_rounds SET status='cancelled',completed_at=? WHERE meeting_id=? AND status='running'", (now(), identifier))
                self.store.audit(db, meeting['project_id'], None, actor['id'], 'meeting_concluded', {'meeting_id': identifier, 'actions': len(values['actions'])})
        return self.detail(actor, identifier)

    @staticmethod
    def _valid_turn(db, meeting, turn):
        worker = db.execute('SELECT state,version FROM workers WHERE project_id=? AND id=?', (meeting['project_id'], turn['worker_id'])).fetchone()
        project = db.execute('SELECT version FROM projects WHERE id=?', (meeting['project_id'],)).fetchone()
        round_grant = db.execute('SELECT started_by FROM meeting_rounds WHERE meeting_id=? AND number=?',
            (meeting['id'], turn['round_number'])).fetchone()
        initiator = round_grant['started_by'] if round_grant and round_grant['started_by'] else meeting['host_id']
        authority = db.execute('SELECT roles,projects FROM users WHERE id=?', (initiator,)).fetchone()
        authority_projects = json.loads(authority['projects']) if authority else []
        can_manage = bool(authority and (initiator == meeting['host_id'] or
            set(json.loads(authority['roles'])).intersection({'owner', 'assigner'})))
        return bool(meeting['status'] != 'concluded' and project and project['version'] == turn['project_version']
            and worker and worker['state'] == 'active' and worker['version'] == turn['role_version']
            and can_manage and ('*' in authority_projects or meeting['project_id'] in authority_projects))

    @staticmethod
    def _cancel_turn(db, turn, reason):
        db.execute("UPDATE meeting_turns SET status='cancelled',error=?,completed_at=? WHERE id=? AND status IN ('pending','queued','running')", (reason, now(), turn['id']))
        if turn['job_id']:
            db.execute("UPDATE jobs SET status='cancelled',claim_token=NULL,error=?,updated_at=? WHERE id=? AND status IN ('queued','running','superseded')", (reason, now(), turn['job_id']))

    def _advance(self, db, meeting):
        if meeting['status'] == 'concluded':
            return
        if db.execute("SELECT 1 FROM meeting_turns WHERE meeting_id=? AND round_number=? AND status IN ('queued','running')", (meeting['id'], meeting['current_round'])).fetchone():
            return
        for turn in db.execute("SELECT * FROM meeting_turns WHERE meeting_id=? AND round_number=? AND status='pending' ORDER BY position", (meeting['id'], meeting['current_round'])).fetchall():
            if not self._valid_turn(db, meeting, turn):
                self._cancel_turn(db, turn, 'Phân công hoặc cấu hình dự án đã thay đổi.')
                continue
            job = self.store.enqueue_in_transaction(db, meeting['project_id'], turn['worker_id'],
                meeting['title'] + ' · Vòng ' + str(turn['round_number']), {'meeting_id': meeting['id'], 'meeting_turn_id': turn['id']},
                'meeting_turn', turn['id'], turn['id'], '', db.execute(
                    'SELECT started_by FROM meeting_rounds WHERE meeting_id=? AND number=?',
                    (meeting['id'], turn['round_number'])).fetchone()[0] or meeting['host_id'],
                expected_version=turn['project_version'], expected_worker_version=turn['role_version'])
            db.execute("UPDATE meeting_turns SET job_id=?,status='queued' WHERE id=?", (job['id'], turn['id']))
            return
        db.execute("UPDATE meeting_rounds SET status='completed',completed_at=? WHERE meeting_id=? AND number=? AND status='running'", (now(), meeting['id'], meeting['current_round']))
        if meeting['current_round']:
            db.execute("UPDATE meetings SET status='awaiting_host',updated_at=? WHERE id=? AND status!='concluded'", (now(), meeting['id']))

    def _reconcile_meeting(self, db, meeting):
        for turn in db.execute("SELECT * FROM meeting_turns WHERE meeting_id=? AND status IN ('pending','queued','running') ORDER BY round_number,position", (meeting['id'],)).fetchall():
            if not self._valid_turn(db, meeting, turn):
                self._cancel_turn(db, turn, 'Phân công hoặc cấu hình dự án đã thay đổi.')
            elif turn['job_id']:
                job = db.execute('SELECT status,error FROM jobs WHERE id=?', (turn['job_id'],)).fetchone()
                if not job or job['status'] in ('cancelled', 'superseded', 'rejected'):
                    self._cancel_turn(db, turn, 'Lượt phát biểu đã bị thu hồi.')
                elif job['status'] == 'exception':
                    db.execute("UPDATE meeting_turns SET status='failed',error=?,completed_at=? WHERE id=?", (redact(job['error']), now(), turn['id']))
                elif job['status'] in ('queued', 'running'):
                    db.execute('UPDATE meeting_turns SET status=? WHERE id=?', (job['status'], turn['id']))
        self._advance(db, meeting)

    def reconcile(self):
        with self.store.transaction() as db:
            for meeting in db.execute("SELECT * FROM meetings WHERE status='round_running'").fetchall():
                self._reconcile_meeting(db, dict(meeting))

    @staticmethod
    def _associated(db, job):
        if job['source_kind'] != 'meeting_turn':
            return None
        return db.execute('''SELECT t.* FROM meeting_turns t JOIN meetings m ON m.id=t.meeting_id
            JOIN meeting_participants p ON p.meeting_id=m.id AND p.worker_id=t.worker_id
            WHERE t.job_id=? AND t.worker_id=? AND m.project_id=? AND t.id=?''',
            (job['id'], job['worker_id'], job['project_id'], job['source_key'])).fetchone()

    def valid(self, job):
        with self.store.transaction() as db:
            turn = self._associated(db, job)
            if not turn:
                return False
            meeting = dict(db.execute('SELECT * FROM meetings WHERE id=?', (turn['meeting_id'],)).fetchone())
            return turn['status'] in ('queued', 'running') and self._valid_turn(db, meeting, turn)

    def payload(self, job):
        with self.store.transaction() as db:
            turn = self._associated(db, job)
            if not turn:
                raise DomainError(409, 'Lượt phát biểu không có liên kết cuộc họp hợp lệ.')
            meeting = dict(db.execute('SELECT * FROM meetings WHERE id=?', (turn['meeting_id'],)).fetchone())
            if not self._valid_turn(db, meeting, turn):
                raise DomainError(409, 'Quyền hoặc cuộc họp đã thay đổi.')
            project = self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?', (job['project_id'],)).fetchone())
            from app.frameworks import framework_notes
            transcript = []
            for row in reversed(db.execute('''SELECT kind,author_name,worker_id,text,round_number FROM meeting_messages
                WHERE meeting_id=? ORDER BY sequence DESC LIMIT 30''', (meeting['id'],)).fetchall()):
                transcript.append({**dict(row), 'text': row['text'][:1600]})
            employee = self._employee(db, job['worker_id'])
            return _clean({'employee_context': {'employee_id': job['worker_id'], 'name': employee['name'],
                'mission': employee['mission'][:2000], 'project_id': job['project_id'], 'skill': skill_info(job['worker_id']),
                'authority': 'meeting_opinion', 'delegated_actions': []},
                'meeting': {'id': meeting['id'], 'title': meeting['title'], 'agenda': meeting['agenda'],
                    'round_number': turn['round_number'], 'transcript': transcript},
                'project': {'id': job['project_id'], 'name': project['name'], 'repo': project['repo'],
                    'framework_notes': framework_notes(project)[:8000]}})

    def complete(self, job, result):
        with self.store.transaction() as db:
            turn = self._associated(db, job)
            if not turn:
                return False
            meeting = dict(db.execute('SELECT * FROM meetings WHERE id=?', (turn['meeting_id'],)).fetchone())
            claim = db.execute("SELECT 1 FROM jobs WHERE id=? AND status='running' AND claim_token=?", (job['id'], job['claim_token'])).fetchone()
            if not claim or turn['status'] not in ('queued', 'running') or not self._valid_turn(db, meeting, turn):
                self._reconcile_meeting(db, meeting)
                return False
            text = result.get('markdown') or result.get('summary')
            if not isinstance(text, str) or not text.strip():
                raise DomainError(422, 'Codex không trả về nội dung phát biểu hợp lệ.')
            evidence = result.get('evidence', [])
            if not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
                raise DomainError(422, 'Nguồn phát biểu không hợp lệ.')
            employee = self._employee(db, job['worker_id'])
            db.execute('''INSERT INTO meeting_messages(id,meeting_id,kind,author_id,author_name,worker_id,text,evidence,round_number,turn_id,created_at)
                VALUES(?,?,'dw',?,?,?,?,?,?,?,?)''', (uid(), meeting['id'], job['worker_id'], employee['name'], job['worker_id'],
                    redact(text)[:16000], _json(_clean(evidence[:30])), turn['round_number'], turn['id'], now()))
            db.execute("UPDATE jobs SET status='completed',claim_token=NULL,updated_at=?,due_at=NULL WHERE id=?", (now(), job['id']))
            db.execute("UPDATE meeting_turns SET status='completed',completed_at=? WHERE id=?", (now(), turn['id']))
            db.execute('UPDATE meetings SET updated_at=? WHERE id=?', (now(), meeting['id']))
            self._advance(db, meeting)
            return True

    def fail(self, job, message):
        """Record a failed utterance without review, business or mail events."""
        with self.store.transaction() as db:
            claim = db.execute("SELECT 1 FROM jobs WHERE id=? AND status='running' AND claim_token=?", (job['id'], job['claim_token'])).fetchone()
            if not claim:
                return
            turn = self._associated(db, job)
            if turn:
                meeting = dict(db.execute('SELECT * FROM meetings WHERE id=?', (turn['meeting_id'],)).fetchone())
                if not self._valid_turn(db, meeting, turn):
                    self._reconcile_meeting(db, meeting)
                    return
            message = redact(message)[:1000]
            db.execute("UPDATE jobs SET status='exception',claim_token=NULL,error=?,updated_at=? WHERE id=?", (message, now(), job['id']))
            if turn:
                db.execute("UPDATE meeting_turns SET status='failed',error=?,completed_at=? WHERE id=?", (message, now(), turn['id']))
                self.store.audit(db, job['project_id'], job['id'], job['worker_id'], 'meeting_turn_failed', {'meeting_id': meeting['id']})
                self._advance(db, meeting)


def register_routes(app, store, runtime, current_user):
    meetings = runtime.meetings

    @app.get('/api/meetings')
    def meeting_list(project_id: str | None = None, actor=Depends(current_user)):
        return meetings.list(actor, project_id)

    @app.post('/api/projects/{project_id}/meetings')
    def meeting_create(project_id: str, values: MeetingInput, actor=Depends(current_user)):
        return meetings.create(actor, project_id, values.model_dump())

    @app.get('/api/meetings/{meeting_id}')
    def meeting_detail(meeting_id: str, actor=Depends(current_user)):
        return meetings.detail(actor, meeting_id)

    @app.post('/api/meetings/{meeting_id}/messages')
    def meeting_message(meeting_id: str, values: MessageInput, actor=Depends(current_user)):
        return meetings.message(actor, meeting_id, values.text)

    @app.post('/api/meetings/{meeting_id}/rounds')
    def meeting_round(meeting_id: str, actor=Depends(current_user)):
        return meetings.start_round(actor, meeting_id)

    @app.put('/api/meetings/{meeting_id}/minutes')
    def meeting_minutes(meeting_id: str, values: MinutesInput, actor=Depends(current_user)):
        return meetings.save_minutes(actor, meeting_id, values.model_dump())

    @app.post('/api/meetings/{meeting_id}/conclude')
    def meeting_conclude(meeting_id: str, values: ConclusionInput, actor=Depends(current_user)):
        result = meetings.conclude(actor, meeting_id, values.model_dump())
        runtime.cancel(result['meeting']['project_id'])
        return result
