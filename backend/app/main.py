"""HTTP API and local workbench entry point."""

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.connectors import GitHubClient, redact
from app.assignments import register_routes as register_assignment_routes
from app.meetings import register_routes as register_meeting_routes
from app.reports import register_routes as register_report_routes
from app.dashboard import clean as clean_case_detail, snapshot as dashboard_snapshot
from app.email_notifications import EmailNotifications
from app.mail_transport import MailConfig
from app.runtime import InstanceLock, Runtime
from app.roles import load_skill
from app.paths import PROJECT_ROOT, FRONTEND_ROOT, configured_data_directory
from app.origin_policy import OriginPolicy
from app.samples import SAMPLES
from app.store import DomainError, Store, uid, now

ROOT = PROJECT_ROOT


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class AuthInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)


class Login(AuthInput):
    username: str | None = Field(default=None, min_length=1, max_length=64)
    password: str | None = Field(default=None, min_length=12, max_length=128, repr=False)
    token: str | None = Field(default=None, min_length=1, max_length=300, repr=False)

    @model_validator(mode='after')
    def credentials(self):
        if self.token is not None:
            if self.username is not None or self.password is not None:
                raise ValueError('Thông tin đăng nhập không hợp lệ.')
        elif self.username is None or self.password is None:
            raise ValueError('Thông tin đăng nhập không hợp lệ.')
        return self


class PasswordChange(AuthInput):
    current_password: str = Field(min_length=12, max_length=128, repr=False)
    new_password: str = Field(min_length=12, max_length=128, repr=False)


class ProjectInput(Input):
    name: str = Field(min_length=1, max_length=150)
    repo: str = Field(default='', max_length=250)
    github_mode: Literal['read_only', 'read_write'] = 'read_only'
    framework_notes: str = Field(default='', max_length=20000)
    auto_sync: bool = True
    bug_autopublish: bool = True
    bug_handoff_kind: Literal['dw','github'] = 'dw'
    bug_handoff_target: str = Field(default='DW-L01', min_length=1, max_length=100)
    monitor_interval_seconds: int = Field(default=60, ge=10, le=3600)
    team_autonomy: bool = True
    handoff_routes: dict = Field(default_factory=dict)
    automation: dict = Field(default_factory=dict)
    actions: dict = Field(default_factory=dict)


class Commission(Input):
    business_owner: str
    work_assigner: str
    validator: str
    backup_validator: str
    technical_owner: str
    sla_hours: float = Field(default=4, ge=0.1, le=168, allow_inf_nan=False)


class StateInput(Input):
    state: Literal['active', 'paused']


class JobInput(Input):
    worker_id: str
    title: str = Field(min_length=1, max_length=250)
    body: str = Field(min_length=1, max_length=60000)
    approved_testcase: bool = False


class ReviewInput(Input):
    artifact_id: str
    decision: Literal['approve', 'revise', 'reject']
    reason: str = Field(default='', max_length=10000)
    minutes: float = Field(default=0, ge=0, le=10000, allow_inf_nan=False)


class CompleteInput(Input):
    note: str = Field(min_length=1, max_length=10000)
    minutes: float = Field(default=0, ge=0, le=10000, allow_inf_nan=False)


class RetryInput(Input):
    supplement: str = Field(default='', max_length=20000)
    approved_testcase: bool | None = None


class CaseVerification(Input):
    note: str = Field(min_length=1, max_length=10000)
    evidence: list[str] = Field(min_length=1, max_length=20)


class CaseReopen(Input):
    note: str = Field(min_length=1, max_length=10000)


class EmployeeInput(Input):
    name: str = Field(min_length=1, max_length=150)
    mission: str = Field(min_length=1, max_length=5000)


class HandoffComplete(Input):
    note: str = Field(min_length=1,max_length=10000)


def create_app(data_dir=None, background=True, runner=None, github=None, writer=None, automation=None, reviews=None, actions=None,ci_writer=None,ui_demo=None):
    origin_policy = OriginPolicy(os.getenv('DW_PUBLIC_ORIGIN', ''))
    directory = configured_data_directory(data_dir)
    store = Store(directory / 'digital-worker.sqlite3')
    runtime = Runtime(store, runner=runner, github=github, writer=writer,automation=automation,reviews=reviews,actions=actions,ci_writer=ci_writer)
    is_ui_demo = os.getenv('DW_UI_DEMO') == '1' if ui_demo is None else bool(ui_demo)
    if is_ui_demo:
        # Applied before any background task starts, regardless of Gmail env.
        runtime.notifications = EmailNotifications(store, config=MailConfig())
    lock = InstanceLock(directory)

    @asynccontextmanager
    async def lifespan(app):
        tasks = []
        if background:
            lock.acquire()
        try:
            store.bootstrap(directory)
            if background:
                store.recover_interrupted()
                tasks = [asyncio.create_task(runtime.process()), asyncio.create_task(runtime.poll()),asyncio.create_task(runtime.notify())]
            yield
        finally:
            runtime.stop()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            lock.close()

    app = FastAPI(title='Digital Worker Testing', version='0.1.0', lifespan=lifespan)
    app.state.store = store
    app.state.runtime = runtime
    app.state.ui_demo = is_ui_demo
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=origin_policy.allowed_hosts)

    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse({'detail': error.detail}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        if request.url.path in ('/api/login', '/api/account/password'):
            # Pydantic errors normally include the offending value and request body.
            return JSONResponse({'detail': 'Thông tin đăng nhập không hợp lệ.'}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.middleware('http')
    async def boundaries(request, call_next):
        if request.method in ('POST', 'PATCH', 'PUT', 'DELETE'):
            if not origin_policy.allows(request):
                return JSONResponse({'detail': 'Địa chỉ truy cập chưa được workspace cho phép.'}, status_code=403)
            try:
                if int(request.headers.get('content-length', '0')) > 1_000_000:
                    return JSONResponse({'detail': 'Dữ liệu vượt giới hạn 1 MB.'}, status_code=413)
            except ValueError:
                return JSONResponse({'detail': 'Content-Length không hợp lệ.'}, status_code=400)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    def current_user(request: Request):
        bearer = request.headers.get('authorization', '')
        if bearer.startswith('Bearer '):
            return store.authenticate(bearer[7:])
        return store.session(request.cookies.get('dw_session', ''))

    register_assignment_routes(app, store, runtime, current_user)
    register_meeting_routes(app, store, runtime, current_user)
    register_report_routes(app, store, runtime, current_user)

    @app.get('/api/health')
    def health():
        return {'status': 'ok', 'codex_available': runtime.runner.available(), 'github_available': runtime.github.available(),
                'ui_demo':is_ui_demo, 'mail_enabled':runtime.notifications.config.mode in {'gmail','gmail_mcp'}}

    @app.post('/api/login')
    def login(values: Login, request: Request, response: Response):
        if values.token is not None:
            actor, token = store.token_login(values.token)
        else:
            actor, token = store.password_login(values.username, values.password,
                                                client_key=request.client.host if request.client else 'local')
        response.set_cookie('dw_session', token, httponly=True, secure=request.url.scheme == 'https', samesite='strict', max_age=43200)
        return {'user': actor}

    @app.post('/api/account/password')
    def password_change(values: PasswordChange, request: Request, response: Response):
        actor, token = store.change_password(request.cookies.get('dw_session', ''), values.current_password, values.new_password)
        response.set_cookie('dw_session', token, httponly=True, secure=request.url.scheme == 'https', samesite='strict', max_age=43200)
        return {'user': actor}

    @app.post('/api/logout')
    def logout(request: Request, response: Response):
        store.logout(request.cookies.get('dw_session', ''))
        response.delete_cookie('dw_session')
        return {'ok': True}

    @app.get('/api/me')
    def me(actor=Depends(current_user)):
        return {'user': actor, 'users': store.people(actor)}

    @app.get('/api/projects')
    def projects(actor=Depends(current_user)):
        return store.projects(actor)

    @app.get('/api/dashboard')
    def dashboard(project_id: str | None = None, actor=Depends(current_user)):
        return dashboard_snapshot(runtime, actor, project_id or None, ui_demo=is_ui_demo)

    @app.get('/api/cases/{case_id}')
    def case_detail(case_id: str, actor=Depends(current_user)):
        detail = runtime.cases.detail(actor, case_id)
        with store.transaction() as db:
            runtime.cases.reconcile_in_transaction(store, db, detail['case']['project_id'])
        return clean_case_detail(runtime.cases.detail(actor, case_id))

    @app.post('/api/cases/{case_id}/verify')
    def case_verify(case_id: str, values: CaseVerification, actor=Depends(current_user)):
        runtime.cases.verify(actor, case_id, redact(values.note), [redact(item) for item in values.evidence])
        return clean_case_detail(runtime.cases.detail(actor, case_id))

    @app.post('/api/cases/{case_id}/reopen')
    def case_reopen(case_id: str, values: CaseReopen, actor=Depends(current_user)):
        runtime.cases.reopen(actor, case_id, redact(values.note))
        return clean_case_detail(runtime.cases.detail(actor, case_id))

    @app.get('/api/notifications')
    def notifications(actor=Depends(current_user)):
        return store.notifications(actor)

    @app.post('/api/notifications/{event_id}/read')
    def read_notification(event_id: int, actor=Depends(current_user)):
        store.read_notification(actor, event_id)
        return {'ok': True}

    @app.get('/api/employees')
    def employees(actor=Depends(current_user)):
        return runtime.office.list(actor)

    @app.get('/api/employees/{employee_id}')
    def employee(employee_id: str, actor=Depends(current_user)):
        return runtime.office.detail(actor, employee_id)

    @app.get('/api/employees/{employee_id}/skill')
    def employee_skill(employee_id: str, actor=Depends(current_user)):
        runtime.office.detail(actor, employee_id)
        return Response(load_skill(employee_id), media_type='text/markdown', headers={'Content-Disposition': f'attachment; filename="{employee_id}-SKILL.md"'})

    @app.patch('/api/employees/{employee_id}')
    def employee_update(employee_id: str, values: EmployeeInput, actor=Depends(current_user)):
        return runtime.office.update(actor, employee_id, {'name': redact(values.name), 'mission': redact(values.mission)})

    @app.post('/api/employees/{employee_id}/plan')
    def employee_plan(employee_id: str, actor=Depends(current_user)):
        return runtime.office.plan(actor, employee_id)

    def project_values(values):
        data = values.model_dump()
        if data['repo']:
            try:
                data['repo'] = GitHubClient.normalize_repo(data['repo'])
            except ValueError as error:
                raise DomainError(422, str(error)) from error
        data['framework_notes'] = redact(data['framework_notes'])
        return data

    @app.post('/api/projects')
    def create_project(values: ProjectInput, actor=Depends(current_user)):
        return store.create_project(actor, project_values(values))

    @app.patch('/api/projects/{project_id}')
    def update_project(project_id: str, values: ProjectInput, actor=Depends(current_user)):
        data = project_values(values)
        result = store.update_project(actor, project_id, data)
        runtime.cancel(project_id)
        return result

    @app.get('/api/projects/{project_id}/workers')
    def workers(project_id: str, actor=Depends(current_user)):
        store.project(project_id, actor)
        return store.workers(actor, project_id)

    @app.get('/api/projects/{project_id}/actions')
    def actions_detail(project_id: str,actor=Depends(current_user)):
        return runtime.ci.detail(actor,project_id)

    @app.post('/api/projects/{project_id}/workers/{worker_id}/commission')
    def commission(project_id: str, worker_id: str, values: Commission, actor=Depends(current_user)):
        result = store.commission(actor, project_id, worker_id, values.model_dump())
        runtime.cancel(project_id, worker_id)
        return result

    @app.post('/api/projects/{project_id}/workers/{worker_id}/state')
    def state(project_id: str, worker_id: str, values: StateInput, actor=Depends(current_user)):
        store.worker_state(actor, project_id, worker_id, values.state)
        if values.state == 'paused':
            runtime.cancel(project_id, worker_id)
        return {'ok': True}

    @app.post('/api/projects/{project_id}/sync')
    async def sync(project_id: str, actor=Depends(current_user)):
        return await asyncio.to_thread(runtime.sync, project_id, actor)

    @app.post('/api/projects/{project_id}/samples')
    def samples(project_id: str, actor=Depends(current_user)):
        store.authorize(actor, project_id, ('owner', 'assigner'))
        workers = store.workers(actor, project_id)
        created = skipped = 0
        for worker in workers:
            if worker['state'] != 'active':
                skipped += 1
                continue
            payload = {**SAMPLES[worker['id']], 'source_kind': 'sample', 'labels': [worker['label']]}
            known = {job['id'] for job in store.jobs(actor, project_id)}
            job = store.enqueue(project_id, worker['id'], '[Mẫu local] ' + payload['title'], payload, 'sample', worker['id'], '1', '', actor['id'])
            if job['id'] in known:
                skipped += 1
            else:
                created += 1
        return {'created': created, 'skipped': skipped}

    @app.get('/api/projects/{project_id}/jobs')
    def jobs(project_id: str, actor=Depends(current_user)):
        store.project(project_id, actor)
        return store.jobs(actor, project_id)

    @app.post('/api/projects/{project_id}/jobs')
    def create_job(project_id: str, values: JobInput, actor=Depends(current_user)):
        store.authorize(actor, project_id, ('owner', 'assigner'))
        payload = {**values.model_dump(), 'body': redact(values.body), 'source_kind': 'manual'}
        if values.approved_testcase:
            payload['testcase_approval']={'kind':'work_assigner_confirmation','actor_id':actor['id'],'at':now()}
        return store.enqueue(project_id, values.worker_id, values.title, payload, 'manual', uid(), '1', '', actor['id'])

    @app.get('/api/projects/{project_id}/metrics')
    def metrics(project_id: str, actor=Depends(current_user)):
        return store.metrics(actor, project_id)

    @app.get('/api/jobs/{job_id}')
    def detail(job_id: str, actor=Depends(current_user)):
        value = store.detail(actor, job_id)
        value['job']['github_mode'] = store.project(value['job']['project_id'], actor)['github_mode']
        return {**value,'handoffs':runtime.autonomy.team.receipts(actor,job_id=job_id)['items'],
                'automation_run':runtime.automation.detail(actor,job_id),'pr_reviews':runtime.pr_reviews.detail(actor,job_id)}

    @app.get('/api/jobs/{job_id}/pr-reviews')
    def pr_reviews(job_id: str,actor=Depends(current_user)):
        return runtime.pr_reviews.detail(actor,job_id)

    @app.get('/api/jobs/{job_id}/automation/logs/{check_id}')
    def automation_log(job_id: str,check_id: str,actor=Depends(current_user)):
        return Response(runtime.automation.log(actor,job_id,check_id),media_type='text/plain')

    @app.get('/api/handoffs')
    def handoffs(project_id: str | None = None, actor=Depends(current_user)):
        return runtime.autonomy.team.receipts(actor,project_id=project_id)

    @app.post('/api/handoffs/{receipt_id}/accept')
    def handoff_accept(receipt_id: str, actor=Depends(current_user)):
        runtime.autonomy.team.receipt_action(actor,receipt_id,'accept')
        return {'ok':True}

    @app.post('/api/handoffs/{receipt_id}/complete')
    def handoff_complete(receipt_id: str, values: HandoffComplete, actor=Depends(current_user)):
        runtime.autonomy.team.receipt_action(actor,receipt_id,'complete',redact(values.note))
        return {'ok':True}

    @app.post('/api/handoffs/{receipt_id}/revise')
    def handoff_revise(receipt_id: str,values: HandoffComplete,actor=Depends(current_user)):
        runtime.autonomy.team.receipt_action(actor,receipt_id,'revise',redact(values.note))
        return {'ok':True}

    @app.post('/api/jobs/{job_id}/review')
    def review(job_id: str, values: ReviewInput, actor=Depends(current_user)):
        store.review(actor, job_id, values.artifact_id, values.decision, redact(values.reason), values.minutes)
        return store.detail(actor, job_id)

    @app.post('/api/jobs/{job_id}/complete')
    def complete(job_id: str, values: CompleteInput, actor=Depends(current_user)):
        store.complete(actor, job_id, redact(values.note), values.minutes)
        return store.detail(actor, job_id)

    @app.post('/api/jobs/{job_id}/retry')
    def retry(job_id: str, values: RetryInput, actor=Depends(current_user)):
        runtime.automation.prepare_retry(actor,job_id,redact(values.supplement))
        if runtime.autonomy.resume_confirmed(actor, job_id, redact(values.supplement)):
            return store.detail(actor, job_id)
        store.retry(actor, job_id, redact(values.supplement), approved_testcase=values.approved_testcase)
        return store.detail(actor, job_id)

    @app.get('/api/jobs/{job_id}/export')
    def export(job_id: str, actor=Depends(current_user)):
        data = store.detail(actor, job_id)
        if not data['artifacts']:
            raise DomainError(409, 'Ca chưa có bản nháp để xuất.')
        artifact = data['artifacts'][-1]
        return FileResponse(runtime.reports.file(actor, job_id, 'md', artifact['version']), media_type='text/markdown',
                            filename=f'{job_id}-v{artifact["version"]}.md')

    web = FRONTEND_ROOT
    if web.exists():
        app.mount('/static', StaticFiles(directory=web), name='static')

    @app.get('/')
    def index():
        return FileResponse(web / 'index.html')

    return app
