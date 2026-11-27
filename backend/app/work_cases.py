"""Follow a source problem across DW jobs, handoffs and human verification."""

from collections import defaultdict
import json

from app.connectors import redact
from app.issue_content import content_fingerprint
from app.store import DomainError, digest, now, uid


STATES = ('open', 'working', 'waiting_human', 'blocked', 'awaiting_verification', 'verified', 'superseded')
RETIRED = {'superseded', 'cancelled'}


class WorkCases:
    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS work_cases (
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,root_job_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,owner TEXT NOT NULL,state TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,
                snapshot TEXT NOT NULL DEFAULT '',verification TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''')
            db.execute('CREATE TABLE IF NOT EXISTS case_steps(case_id TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE,PRIMARY KEY(case_id,job_id))')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(work_cases)')}
            for column in ('identity', 'merged_into', 'assignee', 'current_job_id', 'blocker', 'latest_feedback'):
                if column not in columns:
                    db.execute(f"ALTER TABLE work_cases ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS case_identity ON work_cases(project_id,identity)
                          WHERE identity!='' AND merged_into=''""")
            if 'latest_feedback' not in columns:
                for case in db.execute("SELECT * FROM work_cases WHERE verification IS NOT NULL").fetchall():
                    attestation = json.loads(case['verification'])
                    note = attestation['note']
                    evidence = attestation['evidence']
                    recorded = db.execute("""SELECT 1 FROM audit WHERE project_id=? AND action='case_verified'
                                      AND json_extract(detail,'$.case_id')=? AND actor=?
                                      AND json_extract(detail,'$.message')=? LIMIT 1""",
                                      (case['project_id'], case['id'], attestation['actor'], note)).fetchone()
                    if not recorded:
                        # An imported legacy case can carry an attestation without an audit stream.
                        self._event(store, db, case, case['root_job_id'], attestation['actor'], 'case_verification_archived',
                                    'verified', case['revision'], case['owner'], note, evidence)
                    db.execute('UPDATE work_cases SET latest_feedback=? WHERE id=?',
                               (json.dumps(attestation, ensure_ascii=False), case['id']))

    @staticmethod
    def _lineage(job, jobs):
        """Prefer the immediate parent so an obsolete intermediate step retires its branch."""
        path = []
        project_id = job['project_id']
        while job and job['project_id'] == project_id and job['id'] not in path and len(path) < 32:
            path.append(job['id'])
            origin = job['input'].get('origin_job_id') or job['input'].get('collaboration', {}).get('root_job_id')
            if not origin or origin == job['id']:
                return path
            job = jobs.get(origin)
        return []

    @staticmethod
    def _repo_epochs(db, project_id):
        # The project audit retains each repo assignment, including away-and-back.
        epochs = []
        for event in db.execute("""SELECT id,created_at,detail FROM audit WHERE project_id=?
                              AND action IN ('project_created','project_updated') ORDER BY id""", (project_id,)):
            detail = json.loads(event['detail'])
            if 'repo' in detail:
                repo = (detail.get('repo') or '').casefold()
                if not epochs or repo != epochs[-1][1]:
                    epochs.append((event['created_at'], repo, event['id']))
        return epochs

    @staticmethod
    def _source(root, epochs):
        kind = root['source_kind']
        if kind not in ('github', 'github_actions'):
            return 'job:' + root['id'], None
        payload = root['input']
        key = root['source_key'].casefold()
        if kind == 'github_actions':
            # Store owns this key: repo:actions:run:attempt.
            source, _, attempt = key.rpartition(':')
            if not source or not attempt.isdecimal():
                return 'job:' + root['id'], None
            version = int(attempt)
            key = source
        else:
            version = content_fingerprint({'title': payload.get('title', root['title']),
                        'body': payload.get('body', ''), 'labels': payload.get('labels', []),
                        'issue_type': payload.get('issue_type')})
        epoch = next((event_id for started, _, event_id in reversed(epochs)
                      if started <= root['created_at']), payload.get('project_binding_started', 'legacy'))
        return json.dumps([kind, epoch, key]), (payload.get('project_version'), version)

    def reconcile(self):
        with self.store.transaction() as db:
            for project in db.execute('SELECT id FROM projects').fetchall():
                self.reconcile_in_transaction(self.store, db, project['id'])

    @classmethod
    def reconcile_in_transaction(cls, store, db, project_id):
        """Refresh this project's case grants using the caller's open write transaction."""
        jobs = {r['id']: store.unpack(r) for r in db.execute(
            'SELECT * FROM jobs WHERE project_id=? ORDER BY created_at,rowid', (project_id,))}
        if not jobs:
            return
        epochs = cls._repo_epochs(db, project_id)
        groups = defaultdict(list)
        roots = {}
        for job in jobs.values():
            path = cls._lineage(job, jobs)
            if not path:
                continue
            root = jobs[path[-1]]
            if root['source_kind'] in ('schedule', 'sample', 'meeting_turn'):
                continue
            if root['id'] not in roots:
                roots[root['id']] = cls._source(root, epochs)
            identity, _ = roots[root['id']]
            groups[identity].append((job, path))

        cases = db.execute("SELECT * FROM work_cases WHERE project_id=? AND merged_into='' ORDER BY created_at,rowid",
                           (project_id,)).fetchall()
        by_identity = defaultdict(list)
        for case in cases:
            source = roots.get(case['root_job_id'])
            if source:
                by_identity[source[0]].append(case)
        for identity, paths in groups.items():
            root_jobs = [job for job, path in paths if len(path) == 1]
            newest = root_jobs[-1]
            if newest['source_kind'] == 'github_actions':
                newest = max(reversed(root_jobs), key=lambda j: roots[j['id']][1] or (0, 0))
            version = roots[newest['id']][1]
            current_roots = {job['worker_id']: job['id'] for job in root_jobs if roots[job['id']][1] == version}
            active_roots = set(current_roots.values())
            if newest['source_kind'] in ('github', 'github_actions') and epochs and newest['created_at'] < epochs[-1][0]:
                active_roots.clear()
            current = [job for job, path in paths if path[-1] in active_roots
                       and all(jobs[ancestor]['status'] not in RETIRED for ancestor in path)]
            prior = by_identity[identity]
            if prior:
                case = prior[0]
                # Keep legacy IDs, attestations and audit records available after a merge.
                for alias in prior[1:]:
                    db.execute("UPDATE work_cases SET merged_into=?,state='superseded',revision=revision+1 WHERE id=?",
                               (case['id'], alias['id']))
                    db.execute('UPDATE case_steps SET case_id=? WHERE case_id=?', (case['id'], alias['id']))
            else:
                case_id = uid()
                db.execute("""INSERT INTO work_cases(id,project_id,root_job_id,title,owner,state,created_at,updated_at)
                            VALUES(?,?,?,?,?,'open',?,?)""",
                           (case_id, project_id, root_jobs[0]['id'], newest['title'], newest['validator'], now(), now()))
                case = db.execute('SELECT * FROM work_cases WHERE id=?', (case_id,)).fetchone()
            db.executemany('INSERT OR IGNORE INTO case_steps(case_id,job_id) VALUES(?,?)',
                           [(case['id'], job['id']) for job, _ in paths])
            cls._update(store, db, case, identity, newest, current)

    @classmethod
    def _update(cls, store, db, case, identity, root, current):
        appointment = db.execute('SELECT work_assigner FROM workers WHERE project_id=? AND id=?',
                                 (root['project_id'], root['worker_id'])).fetchone()
        owner = appointment['work_assigner'] or root['validator']
        ids = [job['id'] for job in current]
        placeholders = ','.join('?' for _ in ids) or 'NULL'
        receipts = db.execute(f"""SELECT * FROM handoffs WHERE from_job_id IN ({placeholders}) AND project_id=?
                                  AND status IN ('received','working') ORDER BY created_at,id""",
                              (*ids, root['project_id'])).fetchall()
        artifacts = [tuple(r) for r in db.execute(
            f'SELECT job_id,MAX(version) FROM artifacts WHERE job_id IN ({placeholders}) GROUP BY job_id', ids)]
        blocked = db.execute(f"""SELECT d.job_id,d.target,d.last_error FROM deliveries d LEFT JOIN workers w
                                ON w.project_id=d.project_id AND w.id=d.target
                                WHERE d.job_id IN ({placeholders}) AND d.project_id=? AND
                                (d.state IN ('requires_attention','failed') OR
                                 (d.state='queued' AND d.target_kind='dw' AND COALESCE(w.state,'')!='active') OR
                                 (d.state='queued' AND d.last_error!='' AND d.next_attempt_at IS NULL))
                                ORDER BY d.updated_at DESC LIMIT 1""", (*ids, root['project_id'])).fetchone()
        state, step, assignee, blocker = cls._progress(root, current, receipts, blocked, owner)
        if state == 'waiting_human' and any(s['id'] == step and s['status'] == 'needs_input' for s in current):
            artifact = db.execute("""SELECT json_extract(result,'$.missing_information') FROM artifacts
                                     WHERE job_id=? ORDER BY version DESC LIMIT 1""", (step,)).fetchone()
            if artifact and artifact[0]:
                blocker = redact(' / '.join(json.loads(artifact[0])))[:1500] or blocker
        snapshot = digest(json.dumps([sorted((s['id'], s['status']) for s in current), sorted(artifacts),
                                      sorted((r['id'], r['status']) for r in receipts)]))
        if case['state'] == 'verified' and state == 'awaiting_verification' and snapshot == case['snapshot']:
            state = 'verified'
        changed = (state, step, assignee, blocker, owner, snapshot) != (
            case['state'], case['current_job_id'], case['assignee'], case['blocker'], case['owner'], case['snapshot'])
        if not changed and case['identity'] == identity:
            return
        revision = case['revision'] + int(changed)
        db.execute("""UPDATE work_cases SET identity=?,title=?,owner=?,state=?,current_job_id=?,assignee=?,blocker=?,
                     snapshot=?,revision=?,updated_at=?,verification=CASE WHEN ?='verified' THEN verification END WHERE id=?""",
                   (identity, root['title'], owner, state, step, assignee, blocker, snapshot, revision, now(), state, case['id']))
        if changed and state in ('blocked', 'awaiting_verification'):
            action = 'case_attention' if state == 'blocked' else 'case_ready_for_verification'
            message = blocker if state == 'blocked' else 'Phần việc đã bàn giao; cần xác minh kết quả cuối: ' + root['title']
            cls._event(store, db, case, step, 'team-office', action, state, revision, assignee, message, [])

    @staticmethod
    def _progress(root, current, receipts, delivery, owner):
        if not current:
            return 'superseded', root['id'], owner, ''
        by_id = {s['id']: s for s in current}
        if delivery:
            job = by_id[delivery['job_id']]
            return ('blocked', job['id'], job['validator'],
                    redact(delivery['last_error'] or 'Cần kiểm tra bàn giao tới ' + delivery['target'])[:1500])
        for statuses, state in (({'exception', 'rejected'}, 'blocked'), ({'needs_input'}, 'waiting_human')):
            for job in reversed(current):
                if job['status'] in statuses:
                    reason = job['error'] or job['feedback'] or ('Cần bổ sung đầu vào' if state == 'waiting_human' else 'Cần xử lý kết quả')
                    return state, job['id'], job['validator'], redact(reason)[:1500]
        for receipt in receipts:
            if receipt['target_kind'] == 'person':
                return 'waiting_human', receipt['from_job_id'], receipt['target'], redact(receipt['reason'])[:1500]
        for job in reversed(current):
            if job['status'] in ('awaiting_review', 'approved'):
                return 'waiting_human', job['id'], job['validator'], 'Đang chờ người phụ trách xử lý kết quả'
        for job in reversed(current):
            if job['status'] != 'completed':
                return 'working', job['id'], owner, ''
        if receipts:
            return 'working', receipts[0]['from_job_id'], owner, ''
        return 'awaiting_verification', root['id'], owner, ''

    @staticmethod
    def _event(store, db, case, step, actor, action, state, revision, recipient, message, evidence):
        store.audit(db, case['project_id'], step, actor, action,
                    {'case_id': case['id'], 'recipient': recipient, 'state': state, 'revision': revision,
                     'message': message, 'evidence': evidence})

    def list(self, actor, project_id=None):
        if project_id:
            self.store.authorize(actor, project_id)
        with self.store.transaction() as db:
            rows = db.execute("SELECT * FROM work_cases WHERE merged_into='' ORDER BY created_at").fetchall()
        return [dict(r) for r in rows if (not project_id or r['project_id'] == project_id)
                and ('*' in actor['projects'] or r['project_id'] in actor['projects'])]

    def _case(self, db, actor, case_id):
        case = self.store.unpack(db.execute('SELECT * FROM work_cases WHERE id=?', (case_id,)).fetchone())
        self.store.authorize(actor, case['project_id'])
        if case['merged_into']:
            case = self.store.unpack(db.execute('SELECT * FROM work_cases WHERE id=? AND project_id=?',
                                                (case['merged_into'], case['project_id'])).fetchone())
        return case

    def detail(self, actor, case_id):
        with self.store.transaction() as db:
            case = self._case(db, actor, case_id)
            steps = [dict(r) for r in db.execute("""SELECT s.job_id,j.worker_id,j.status,j.source_url,j.validator
                      FROM case_steps s JOIN jobs j ON j.id=s.job_id WHERE s.case_id=? AND j.project_id=?
                      ORDER BY j.created_at,j.rowid""", (case['id'], case['project_id']))]
            if case['verification']:
                case['verification'] = json.loads(case['verification'])
            attestations = []
            for event in db.execute("""SELECT actor,detail,created_at FROM audit WHERE project_id=?
                  AND action IN ('case_verified','case_verification_archived') AND json_extract(detail,'$.case_id')
                  IN (SELECT id FROM work_cases WHERE project_id=? AND (id=? OR merged_into=?)) ORDER BY id""",
                  (case['project_id'], case['project_id'], case['id'], case['id'])):
                data = json.loads(event['detail'])
                attestations.append({'actor': event['actor'], 'note': data['message'],
                                     'evidence': data.get('evidence', []), 'at': event['created_at']})
        return {'case': case, 'steps': steps, 'attestations': attestations}

    def _responsible_case(self, db, actor, case_id):
        case = self._case(db, actor, case_id)
        self.store.authorize(actor, case['project_id'], ('owner', 'assigner', 'validator'))
        self.reconcile_in_transaction(self.store, db, case['project_id'])
        case = self._case(db, actor, case_id)
        appointment = db.execute("""SELECT j.validator,w.validator AS principal,w.backup_validator,w.business_owner
                               FROM jobs j JOIN workers w ON w.project_id=j.project_id AND w.id=j.worker_id
                               WHERE j.id=? AND j.project_id=?""", (case['current_job_id'], case['project_id'])).fetchone()
        responsible = {case['owner'], case['assignee']}
        if appointment:
            responsible.add(appointment['business_owner'])
            if appointment['validator'] in (appointment['principal'], appointment['backup_validator']):
                responsible.add(appointment['validator'])
        if actor['id'] not in responsible:
            raise DomainError(403, 'Chỉ người chịu trách nhiệm được xác nhận kết quả hồ sơ.')
        return case

    def verify(self, actor, case_id, note, evidence):
        if (not isinstance(note, str) or not note.strip() or not isinstance(evidence, list)
                or not 1 <= len(evidence) <= 20
                or not all(isinstance(e, str) and 0 < len(e.strip()) <= 1500 for e in evidence)):
            raise DomainError(422, 'Cần ghi kết quả xác minh và ít nhất một bằng chứng.')
        with self.store.transaction() as db:
            case = self._responsible_case(db, actor, case_id)
            if case['state'] != 'awaiting_verification':
                raise DomainError(409, 'Hồ sơ còn việc/chờ người xử lý hoặc đã thay đổi.')
            verification = {'kind': 'human_attestation', 'actor': actor['id'], 'note': note,
                            'evidence': evidence, 'at': now()}
            encoded = json.dumps(verification, ensure_ascii=False)
            db.execute("""UPDATE work_cases SET state='verified',verification=?,latest_feedback=?,revision=revision+1,
                          updated_at=? WHERE id=?""", (encoded, encoded, now(), case['id']))
            self._event(self.store, db, case, case['current_job_id'], actor['id'], 'case_verified', 'verified',
                        case['revision'] + 1, case['assignee'], note, evidence)

    def reopen(self, actor, case_id, note):
        if not isinstance(note, str) or not note.strip():
            raise DomainError(422, 'Ghi lý do mở lại hồ sơ.')
        with self.store.transaction() as db:
            case = self._responsible_case(db, actor, case_id)
            if case['state'] != 'verified':
                raise DomainError(409, 'Chỉ mở lại hồ sơ đã được xác minh.')
            feedback = {'actor': actor['id'], 'note': note, 'evidence': [], 'at': now()}
            db.execute("""UPDATE work_cases SET state='awaiting_verification',verification=NULL,latest_feedback=?,
                          revision=revision+1,updated_at=? WHERE id=?""",
                       (json.dumps(feedback, ensure_ascii=False), now(), case['id']))
            self._event(self.store, db, case, case['current_job_id'], actor['id'], 'case_attention', 'awaiting_verification',
                        case['revision'] + 1, case['assignee'], 'Hồ sơ mở lại: ' + note, [])

    def summary(self, project_id):
        with self.store.transaction() as db:
            rows = [dict(r) for r in db.execute("""SELECT id,title,state,owner,assignee,blocker,current_job_id,revision,latest_feedback
                    FROM work_cases WHERE project_id=? AND merged_into='' ORDER BY
                    CASE state WHEN 'blocked' THEN 0 WHEN 'waiting_human' THEN 1 WHEN 'awaiting_verification' THEN 2
                    ELSE 3 END,updated_at DESC,id""", (project_id,))]
        visible = rows[:100]
        for row in visible:
            raw = row['latest_feedback']
            feedback = json.loads(raw) if raw else {}
            row['latest_feedback'] = {'note': redact(feedback.get('note', ''))[:500],
                                      'evidence': [redact(e)[:250] for e in feedback.get('evidence', [])[:3]]} if raw else None
        return {'total': len(rows), 'counts': {s: sum(r['state'] == s for r in rows) for s in STATES}, 'cases': visible}
