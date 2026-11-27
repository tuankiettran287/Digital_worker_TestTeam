"""Atomic project appointments and a scoped project portfolio."""

from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.dashboard import OPEN_CASES, clean
from app.employees import ACTIVE_WORK
from app.roles import WORKERS
from app.store import Store
from app.work_cases import WorkCases


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
METRICS = ('appointments', 'active_workers', 'paused_workers', 'total_jobs', 'open_jobs',
           'completed_jobs', 'total_cases', 'open_cases', 'verified_cases')


class Appointment(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    business_owner: Identifier
    work_assigner: Identifier
    validator: Identifier
    backup_validator: Identifier
    technical_owner: Identifier
    sla_hours: float = Field(default=4, ge=0.1, le=168, allow_inf_nan=False)


class BulkAppointments(BaseModel):
    model_config = ConfigDict(extra='forbid')

    project_ids: list[Identifier] = Field(min_length=1, max_length=20)
    worker_ids: list[Identifier] = Field(min_length=1, max_length=7)
    appointment: Appointment

    @field_validator('project_ids', 'worker_ids')
    @classmethod
    def unique_selection(cls, values):
        if len(values) != len(set(values)):
            raise ValueError('Mỗi dự án và DW chỉ được chọn một lần.')
        return values

    @field_validator('worker_ids')
    @classmethod
    def known_workers(cls, values):
        if any(value not in WORKERS for value in values):
            raise ValueError('DW không hợp lệ.')
        return values


class _TransactionStore(Store):
    """Reuse Store's invariants without opening or committing nested connections."""

    def __init__(self, store, connection):
        self.__dict__.update(store.__dict__)
        self._connection = connection

    @contextmanager
    def transaction(self):
        yield self._connection


def bulk_appointments(store, actor, values):
    appointment = values.appointment.model_dump()
    assignments = []
    with store.transaction() as db:
        transaction_store = _TransactionStore(store, db)
        for project_id in values.project_ids:
            transaction_store.authorize(actor, project_id, ('owner',))
            transaction_store.project(project_id)
            for worker_id in values.worker_ids:
                current = transaction_store.unpack(db.execute(
                    'SELECT * FROM workers WHERE project_id=? AND id=?', (project_id, worker_id)).fetchone())
                unchanged = current['state'] == 'active' and all(
                    current[key] == value for key, value in appointment.items())
                if unchanged:
                    # Commission remains the authority on person scope/roles, even
                    # after their permissions changed. Roll back its side effects
                    # for a replay, preserving claims, versions and audit history.
                    db.execute('SAVEPOINT unchanged_appointment')
                    try:
                        transaction_store.commission(actor, project_id, worker_id, appointment)
                    finally:
                        db.execute('ROLLBACK TO SAVEPOINT unchanged_appointment')
                        db.execute('RELEASE SAVEPOINT unchanged_appointment')
                    status = 'unchanged'
                else:
                    transaction_store.commission(actor, project_id, worker_id, appointment)
                    status = 'created' if current['state'] == 'draft' else 'updated'
                assignments.append({'project_id': project_id, 'worker_id': worker_id, 'status': status})
    return {'projects': len(values.project_ids), 'workers': len(values.worker_ids),
            **{status: sum(item['status'] == status for item in assignments)
               for status in ('created', 'updated', 'unchanged')}, 'assignments': assignments}


def portfolio(store, actor):
    projects = []
    totals = dict.fromkeys(METRICS, 0)
    active_workers, paused_workers = set(), set()
    with store.transaction() as db:
        transaction_store = _TransactionStore(store, db)
        for project in transaction_store.projects(actor):
            identifier = project['id']
            WorkCases.reconcile_in_transaction(transaction_store, db, identifier)
            appointments = dict(db.execute('''SELECT state,COUNT(*) FROM workers
                WHERE project_id=? AND state!='draft' GROUP BY state''', (identifier,)))
            for worker in db.execute('SELECT id,state FROM workers WHERE project_id=?', (identifier,)):
                if worker['state'] == 'active':
                    active_workers.add(worker['id'])
                elif worker['state'] == 'paused':
                    paused_workers.add(worker['id'])
            jobs = dict(db.execute('''SELECT status,COUNT(*) FROM jobs
                WHERE project_id=? AND source_kind NOT IN ('sample','meeting_turn') GROUP BY status''', (identifier,)))
            cases = dict(db.execute('''SELECT c.state,COUNT(*) FROM work_cases c JOIN jobs j
                ON j.id=c.root_job_id AND j.project_id=c.project_id
                WHERE c.project_id=? AND c.merged_into='' AND j.source_kind NOT IN ('sample','meeting_turn')
                GROUP BY c.state''', (identifier,)))
            metrics = {
                'appointments': sum(appointments.values()), 'active_workers': appointments.get('active', 0),
                'paused_workers': appointments.get('paused', 0), 'total_jobs': sum(jobs.values()),
                'open_jobs': sum(jobs.get(state, 0) for state in ACTIVE_WORK),
                'completed_jobs': jobs.get('completed', 0), 'total_cases': sum(cases.values()),
                'open_cases': sum(cases.get(state, 0) for state in OPEN_CASES),
                'verified_cases': cases.get('verified', 0),
            }
            projects.append({**clean({key: project[key] for key in
                ('id', 'name', 'repo', 'framework_notes', 'auto_sync', 'last_sync', 'last_error')}),
                'metrics': metrics})
            for key, value in metrics.items():
                totals[key] += value
    totals['active_workers'] = len(active_workers)
    totals['paused_workers'] = len(paused_workers)
    return {'projects': projects, 'totals': {'projects': len(projects), **totals}}


def register_routes(app, store, runtime, current_user):
    @app.get('/api/portfolio')
    def project_portfolio(actor=Depends(current_user)):
        return portfolio(store, actor)

    @app.post('/api/assignments/bulk')
    def assign_bulk(values: BulkAppointments, actor=Depends(current_user)):
        result = bulk_appointments(store, actor, values)
        # Cancellation observes the committed role versions. A failed batch and
        # unchanged appointments never interrupt an employee's current work.
        for item in result['assignments']:
            if item['status'] != 'unchanged':
                runtime.cancel(item['project_id'], item['worker_id'])
        return result
