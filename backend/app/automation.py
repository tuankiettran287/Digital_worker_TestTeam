"""A01's durable code, test, repair, and pull-request responsibility."""

import hashlib
import difflib
import json
import os
import sys
from pathlib import Path

from app.a01_codegen import AutomationCoder,CodeContext,MAX_SNAPSHOT_BYTES
from app.automation_policy import automation_policy
from app.connectors import redact
from app.github_write import SourceChanged
from app.issue_content import content_fingerprint
from app.repository import GitRepository
from app.store import DomainError,now,uid
from app.teamwork import Teamwork
from app.test_execution import CommandRunner


class ExecutionRevoked(RuntimeError):
    pass


class AutomationExecutor:
    def __init__(self,store,coder=None,repository=None,command_runner=None,source_reader=None,review_guard=None):
        self.store=store
        self.coder=coder or AutomationCoder(model=os.getenv('DW_CODEX_MODEL',''),timeout=int(os.getenv('DW_CODEX_TIMEOUT','600')))
        self.repository=repository or GitRepository()
        self.commands=command_runner or CommandRunner()
        self.source_reader=source_reader
        self.review_guard=review_guard
        self.ci_guard=None
        self.root=(store.path.parent/'automation').resolve()
        with store.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS automation_runs (
                job_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,project_version INTEGER NOT NULL,role_version INTEGER NOT NULL,
                repo TEXT NOT NULL,source_key TEXT NOT NULL,business_fingerprint TEXT NOT NULL,phase TEXT NOT NULL,
                remote_effect INTEGER NOT NULL DEFAULT 0,state TEXT NOT NULL,result TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS automation_feedback (
                id TEXT PRIMARY KEY,job_id TEXT NOT NULL,receipt_id TEXT UNIQUE,reviewer TEXT NOT NULL,note TEXT NOT NULL,created_at TEXT NOT NULL)''')
            columns={row['name'] for row in db.execute('PRAGMA table_info(automation_feedback)')}
            if 'state' not in columns:
                db.execute("ALTER TABLE automation_feedback ADD COLUMN state TEXT NOT NULL DEFAULT 'active'")

    @staticmethod
    def enabled(job,project):
        if job['worker_id']!='DW-A01' or job['source_kind']=='sample' or not project['automation']['enabled']:
            return False
        return job['source_kind']=='manual' or bool(job['input'].get('autonomy',{}).get('team_workflow') and project['team_autonomy'] and project['auto_sync'])

    def _guard(self,job,project,cancel_event=None,live=False):
        if cancel_event is not None and cancel_event.is_set():
            raise ExecutionRevoked('Đã hủy tác nghiệp A01.')
        current=self.store.project(job['project_id'])
        if not self.store.claim_valid(job['id'],job['claim_token']) or current['version']!=project['version'] or current['repo']!=project['repo'] or not current['automation']['enabled']:
            raise ExecutionRevoked('Phân công hoặc cấu hình dự án đã thay đổi; dừng tác nghiệp A01.')
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not Teamwork.valid(db,current,row):
                raise ExecutionRevoked('Nguồn bàn giao hoặc test đã duyệt đã thay đổi. Dừng tác nghiệp A01 để nhận phân công hiện hành.')
        source=Teamwork.source(job)
        if live and source and self.source_reader:
            actual=self.source_reader(project['repo'],source['number'])
            if not actual or content_fingerprint(actual)!=content_fingerprint(source):
                raise SourceChanged('Nguồn công việc đã thay đổi hoặc đóng. Giữ kết quả để đối soát trước khi tiếp tục.')
        if self.review_guard:
            self.review_guard(job,current,self._load(job['id']),live=live)
        if self.ci_guard:
            self.ci_guard(job,current,live=live)
        if live:
            # Native reads can outlast a pause/rebind/policy change. Recheck the
            # current local grant immediately before the external effect returns.
            self._guard(job,project,cancel_event,live=False)

    def _load(self,job_id):
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM automation_runs WHERE job_id=?',(job_id,)).fetchone()
        if not row:
            return None
        item=dict(row)
        item.update(json.loads(item.pop('state')))
        item['result']=json.loads(item['result']) if item['result'] else None
        return item

    def _remote_guard(self,job,project,cancel_event=None):
        """Check the current grant at every remote mutation, including retries."""
        self._guard(job,project,cancel_event,live=True)
        if self.store.project(job['project_id']).get('github_mode','read_only')!='read_write':
            raise ExecutionRevoked('GitHub chỉ đọc; giữ thao tác đã gửi để đối soát, không tiếp tục push hoặc PR.')

    @staticmethod
    def _remote_started(run):
        return bool(run['remote_effect'] or any(run.get('publication_attempts',{}).values()) or run.get('pushed') or run.get('pr_url'))

    def _ensure(self,job,project):
        directory=(self.root/job['project_id']/job['id']).resolve()
        if not directory.is_relative_to(self.root) or directory==self.root:
            raise RuntimeError('Thư mục tác nghiệp không hợp lệ.')
        directory.mkdir(parents=True,exist_ok=True)
        source=Teamwork.source(job)
        provenance=Teamwork.provenance(job)
        state={'workspace':str(directory/'repo'),'branch':'codex/dw-a01/'+job['id'],'base_branch':project['automation']['base_branch'],
               'base_commit':'','commit_sha':'','pr_url':'','pr_number':None,'pr_draft':True,'checks':[],
               'fix_round':0,'test_status':'not_run','last_error':'','changed_files':[],'read_paths':[],
               'code_done':False,'setup_done':False,'tests_done':False,'repair_pending':False,'publication_attempts':{'push':0,'pr':0}}
        with self.store.transaction() as db:
            db.execute('''INSERT OR IGNORE INTO automation_runs(job_id,project_id,project_version,role_version,repo,source_key,business_fingerprint,phase,state,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''',(job['id'],project['id'],project['version'],job['role_version'],project['repo'],provenance['root_source_key'],
                content_fingerprint(source) if source else '', 'queued',json.dumps(state),now(),now()))
        return self._load(job['id'])

    def _save(self,job_id,phase=None,result=None,remote_effect=None,clear_result=False,**values):
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM automation_runs WHERE job_id=?',(job_id,)).fetchone()
            state=json.loads(row['state'])
            state.update(values)
            result_json=json.dumps(result,ensure_ascii=False) if result is not None else None if clear_result else row['result']
            db.execute('UPDATE automation_runs SET state=?,phase=?,result=?,remote_effect=?,updated_at=? WHERE job_id=?',
                       (json.dumps(state,ensure_ascii=False),phase or row['phase'],result_json,
                        int(remote_effect) if remote_effect is not None else row['remote_effect'],now(),job_id))
            if phase and phase!=row['phase']:
                self.store.audit(db,row['project_id'],job_id,'DW-A01','automation_progress',{'phase':phase})
        return self._load(job_id)

    def detail(self,actor,job_id):
        self.store.detail(actor,job_id)
        run=self._load(job_id)
        if not run:
            return None
        for check in run['checks']:
            check['log_url']=f'/api/jobs/{job_id}/automation/logs/{check["id"]}'
            check.pop('log_path',None)
        run.pop('result',None)
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pr_review_watch'").fetchone():
                watch=db.execute('SELECT state FROM pr_review_watch WHERE job_id=?',(job_id,)).fetchone()
                run['review_watch']=json.loads(watch['state']) if watch else None
        return run

    def log(self,actor,job_id,check_id):
        self.store.detail(actor,job_id)
        run=self._load(job_id)
        check=next((item for item in (run or {}).get('checks',[]) if item['id']==check_id),None)
        if not check:
            raise DomainError(404,'Không tìm thấy log kiểm tra.')
        path=Path(check['log_path']).resolve()
        if not path.is_relative_to((self.root/run['project_id']/job_id).resolve()):
            raise DomainError(409,'Đường dẫn log không hợp lệ.')
        return redact(path.read_text(encoding='utf-8',errors='replace'))

    def _plan(self,workspace,config,job_id):
        cwd=(workspace/config['workdir']).resolve(strict=True)
        if not cwd.is_relative_to(workspace.resolve()):
            raise ValueError('Thư mục chạy test vượt checkout.')
        setup=config['setup_commands']
        tests=config['test_commands']
        if tests:
            return {'cwd':str(cwd),'setup':setup,'tests':tests}
        from app.frameworks import inspect_files, metadata_files
        profile=inspect_files(metadata_files(workspace), config['workdir'])
        suite=profile['selected']
        if not suite:
            raise ValueError('\n'.join(profile['missing_information']))
        cwd=(workspace/suite['workdir']).resolve(strict=True)
        if not cwd.is_relative_to(workspace.resolve()):
            raise ValueError('Thư mục chạy test vượt checkout.')
        if suite['language']=='Python':
            environment=self.root/'environments'/job_id
            python=environment/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
            auto_setup=[[sys.executable,'-m','venv',str(environment)]]
            if suite['framework']=='pytest':
                auto_setup.append([str(python),'-m','pip','install','pytest'])
            if (cwd/'requirements.txt').is_file():
                auto_setup.append([str(python),'-m','pip','install','-r','requirements.txt'])
            tests=[[str(python),*suite['test_argv'][1:]]]
        else:
            tests=[suite['test_argv']]
            auto_setup=[]
            if tests[0][0]=='npx':
                if (cwd/'pnpm-lock.yaml').is_file() or (cwd/'yarn.lock').is_file():
                    raise ValueError('Đã nhận diện '+suite['framework']+' nhưng repo dùng pnpm/yarn. Cần cấu hình argv chuẩn bị và kiểm tra phù hợp trong phần nâng cao.')
                auto_setup=[['npm','ci' if (cwd/'package-lock.json').is_file() else 'install']]
            elif tests[0][0]=='dotnet':
                auto_setup=[['dotnet','restore']]
        return {'cwd':str(cwd),'setup':setup or auto_setup,'tests':tests,'framework':suite}

    def _implement(self,job,payload,project,context,run,cancel_event,feedback=''):
        self._save(job['id'],phase='repairing' if feedback else 'reading')
        files=context.initial()
        if run['changed_files']:
            files=self._snapshot(files,context.read(run['changed_files']))
        repository={'repo':project['repo'],'branch':run['branch'],'base_branch':run['base_branch'],'base_commit':run['base_commit'],
                    'tree':context.index(),'allowed_paths':project['automation']['allowed_paths'],'workdir':project['automation']['workdir']}
        for _ in range(6):
            self._guard(job,project,cancel_event)
            from app.frameworks import framework_notes
            result=self.coder.run(payload,repository,files,framework_notes=framework_notes(project),feedback=feedback,cancel_event=cancel_event)
            if result['missing_information']:
                return result
            requests=result['read_requests']
            if requests:
                if result['changes']:
                    raise ValueError('A01 phải đọc file cần thiết trước khi gửi thay đổi.')
                files=self._snapshot(files,context.read(requests))
                self._save(job['id'],read_paths=sorted(set(run['read_paths'])|set(files)))
                continue
            self._guard(job,project,cancel_event)
            self._save(job['id'],phase='coding')
            context.validate(result['changes'])
            run=self._save(job['id'],pending_patch={key:result[key] for key in ('changes','summary','markdown','evidence')},read_paths=sorted(files))
            self._apply_pending(job,context,run)
            return None
        raise ValueError('A01 đã đạt giới hạn các lượt đọc bổ sung. Cần thu hẹp phạm vi đầu việc.')

    @staticmethod
    def _snapshot(previous,requested):
        selected=dict(requested)
        size=sum(len(item['text'].encode('utf-8')) for item in selected.values())
        if size>MAX_SNAPSHOT_BYTES:
            raise ValueError('Các file cần đọc cùng lúc vượt giới hạn ngữ cảnh.')
        for path,item in previous.items():
            if path in selected:
                continue
            amount=len(item['text'].encode('utf-8'))
            if size+amount<=MAX_SNAPSHOT_BYTES:
                selected[path]=item
                size+=amount
        return selected

    def _apply_pending(self,job,context,run):
        patch=run['pending_patch']
        remaining=[]
        hashes={}
        for change in patch['changes']:
            expected=hashlib.sha256(change['content'].encode('utf-8')).hexdigest()
            hashes[change['path']]=expected
            try:
                actual=context.read([change['path']])[change['path']]['sha256']
            except ValueError:
                actual=None
            if actual!=expected:
                remaining.append(change)
        context.apply(remaining)
        return self._save(job['id'],pending_patch=None,changed_files=sorted(set(run['changed_files'])|set(hashes)),
                          code_hashes={**run.get('code_hashes',{}),**hashes},code_done=True,repair_pending=False,
                          code_summary=patch['summary'],code_markdown=patch['markdown'],code_evidence=patch['evidence'])

    def _checks(self,job,project,run,kind,commands,cancel_event):
        workspace=Path(run['workspace'])
        directory=workspace.parent/'logs'
        for argv in commands:
            self._guard(job,project,cancel_event)
            check_id=uid()
            substituted=[arg.replace('{python}',sys.executable) for arg in argv]
            record=self.commands.run(substituted,cwd=run['plan']['cwd'],log_path=directory/(check_id+'.log'),timeout=project['automation']['timeout_seconds'],
                                     cancel_event=cancel_event,before_command=lambda:self._guard(job,project,cancel_event))
            record.update(id=check_id,kind=kind,round=run['fix_round'],fix_round=run['fix_round'],revision_round=run.get('revision_round',0))
            run=self._save(job['id'],checks=[*run['checks'],record])
            if record['status']=='cancelled':
                raise ExecutionRevoked('Lượt chạy test đã bị hủy.')
            if record['status']!='passed':
                return run,record['status']
        return run,'passed'

    def _result(self,run,missing=None):
        public={key:run.get(key) for key in ('phase','publication','patch','repo','workspace','branch','base_branch','base_commit','commit_sha','fix_round','revision_round','test_status','pr_url','pr_number','pr_draft','last_error','changed_files','latest_comment_url')}
        public['checks']=[{**{k:v for k,v in check.items() if k!='log_path'},'log_url':f'/api/jobs/{run["job_id"]}/automation/logs/{check["id"]}'} for check in run['checks']]
        description='Đã hoàn tất automation local và lưu bằng chứng kiểm tra' if run['phase']=='local_completed' else 'Đã tạo '+('draft PR' if run.get('pr_draft') else 'PR sẵn sàng review') if run.get('pr_url') else 'Đã kiểm tra, không có thay đổi cần tạo PR' if run['phase']=='unchanged' else 'Đã triển khai script và chạy kiểm tra; đang công bố PR' if run.get('tests_done') and run['phase'] not in ('blocked','requires_attention') else 'A01 cần bổ sung hoặc khắc phục trước khi tiếp tục'
        lines=[description, '', 'Repo: '+run['repo'],'Nhánh: '+run['branch'],'Kết quả test thực tế: '+run['test_status']]
        if run.get('pr_url'):
            lines.append('PR: '+run['pr_url'])
        if run.get('commit_sha'):
            lines.append('Commit: '+run['commit_sha'])
        lines.extend(['','## Thay đổi',run.get('code_markdown',''),'', '## Kiểm tra thực tế'])
        for check in run['checks']:
            lines.extend(['- '+' '.join(check['argv'])+' → '+check['status']+'; exit code '+str(check['exit_code']),
                          '```text',check['tail'][-5000:].replace('```','~~~'),'```'])
        if run.get('last_error'):
            lines.extend(['','## Vướng mắc',run['last_error']])
        return {'summary':description,'markdown':redact('\n'.join(lines)),'missing_information':missing or [],
                'evidence':[*run.get('code_evidence',[]),*([run['pr_url']] if run.get('pr_url') else []),run.get('commit_sha') or run.get('base_commit','')],
                'team_decision':{'outcome':'ready','reason':'Controller ghi nhận kết quả kiểm tra thực tế; cần người phụ trách review trước tích hợp.'},'execution':public}

    @staticmethod
    def _pr_report(run):
        """Keep public evidence within GitHub's body limit, retaining full logs locally."""
        lines=['## Automation implementation','Repo: '+run['repo'],'Base: '+run['base_branch'],
               'Commit: '+run['commit_sha'],'Test status: '+run['test_status'],
               'Repair rounds: '+str(run['fix_round']),'Review revision: '+str(run.get('revision_round',0)),
               '', '## Files', '\n'.join('- '+path for path in run['changed_files'])[:8000],
               '', '## Implementation notes recorded before checks',run.get('code_markdown','')[:6000],
               '', '## Actual controller checks']
        checks=[check for check in run['checks'] if check.get('revision_round',0)==run.get('revision_round',0)]
        tail_size=max(120,min(1800,35000//max(1,len(checks))-350))
        for check in checks:
            lines.extend(['- '+' '.join(check['argv'])[:280]+' | '+check['status']+' | exit '+str(check['exit_code'])+' | repair round '+str(check.get('round',0)),
                          '```text',check['tail'][-tail_size:].replace('```','~~~'),'```'])
        lines.extend(['','Full command logs and versioned evidence remain in DW-A01 job '+run['job_id']+'.'])
        return redact('\n'.join(lines))[:55000]

    def _blocked(self,job,message):
        run=self._save(job['id'],phase='blocked',last_error=redact(message))
        result=self._result(run,[redact(message)])
        self.store_event(job,'automation_blocked',redact(message))
        return result

    def store_event(self,job,action,message):
        with self.store.transaction() as db:
            self.store.audit(db,job['project_id'],job['id'],'DW-A01',action,{'message':message})

    def execute(self,job,payload,project,cancel_event=None):
        run=self._ensure(job,project)
        config=automation_policy(project['automation'])
        try:
            self._guard(job,project,cancel_event,live=True)
            read_only=self.store.project(job['project_id']).get('github_mode','read_only')!='read_write'
            if read_only and self._remote_started(run):
                raise ExecutionRevoked('GitHub chỉ đọc; thao tác công bố cũ cần được đối soát, không chuyển thành kết quả local.')
            if run['project_version']!=project['version'] or run['repo']!=project['repo'] or run['role_version']!=job['role_version']:
                raise ExecutionRevoked('Lần thực thi A01 thuộc cấu hình/bổ nhiệm cũ. Giữ checkout/PR cũ để đối soát.')
            if not project['repo']:
                return self._blocked(job,'PM cần gán repo GitHub cho dự án để A01 đọc code và thực thi automation.')
            if not payload.get('approved_testcase') and not payload.get('automation_maintenance'):
                return self._blocked(job,'Cần test đã được duyệt hoặc bằng chứng bảo trì được giao cho A01.')
            with self.store.transaction() as db:
                feedback=db.execute("""SELECT id,reason AS note,created_at FROM reviews WHERE job_id=? AND decision='revise'
                    UNION ALL SELECT id,note,created_at FROM automation_feedback WHERE job_id=? AND state='active' ORDER BY created_at DESC LIMIT 1""",(job['id'],job['id'])).fetchone()
            local_clarification=run['phase']=='blocked' and (run.get('pr_update_pending') or run.get('revision_pending')) and not run.get('commit_sha') and not run.get('commit_intent')
            if feedback and feedback['id']!=run.get('review_token') and (run['phase'] in ('published','unchanged','local_completed') or local_clarification):
                baseline=run.get('revision_base_commit') if local_clarification else run['commit_sha'] or run['base_commit']
                handled=set(run.get('applied_feedback_tokens',[]))
                if run['phase'] in ('published','unchanged','local_completed') and run.get('review_token'):
                    handled.add(run['review_token'])
                run=self._save(job['id'],phase='repairing',clear_result=True,review_token=feedback['id'],revision_feedback=feedback['note'],
                               applied_feedback_tokens=sorted(handled),
                               revision_round=run.get('revision_round',0)+1,revision_base_commit=baseline,
                               code_done=False,tests_done=False,fix_round=0,repair_pending=False,pending_patch=None,commit_sha='',commit_intent=None,
                               pr_update_pending=bool(run['pr_url']),revision_pending=True,pushed=False,pr_intent=None,publication_attempts={'push':0,'pr':0},last_error='',test_status='not_run')
            if run['result'] and run['phase'] in ('published','unchanged','local_completed'):
                return run['result']
            workspace=Path(run['workspace'])
            if not run['base_commit']:
                self._save(job['id'],phase='checkout')
            prepared=self.repository.prepare(project['repo'],workspace,run['branch'],base_branch=run['base_branch'] or config['base_branch'],cancel_event=cancel_event,
                                             before_effect=lambda:self._guard(job,project,cancel_event))
            if run['base_commit'] and prepared['base_commit']!=run['base_commit']:
                raise ExecutionRevoked('Checkout không còn đúng base commit đã ghi nhận.')
            ci=payload.get('ci_source')
            if ci and (prepared['base_commit']!=ci['head_sha'] or prepared['base_branch']!=ci.get('branch') or
                       ci.get('head_repo','').casefold()!=project['repo'].casefold() or ci.get('event') not in ('push','schedule','workflow_dispatch')):
                return self._blocked(job,'Run CI không khớp nhánh/commit gốc được dự án cho phép sửa. Validator cần xác minh và giao nguồn hiện hành trước khi A01 viết code.')
            run=self._save(job['id'],**prepared)
            context=CodeContext(workspace,config['allowed_paths'])
            if run.get('pending_patch'):
                self._guard(job,project,cancel_event)
                run=self._apply_pending(job,context,run)
            if not run.get('plan'):
                try:
                    run=self._save(job['id'],plan=self._plan(workspace,config,job['id']))
                except (ValueError,OSError) as error:
                    return self._blocked(job,str(error))
            if not run['code_done']:
                missing=self._implement(job,payload,project,context,run,cancel_event,feedback=run.get('revision_feedback') or job.get('feedback',''))
                if missing:
                    return self._blocked(job,'\n'.join(missing['missing_information']))
                run=self._load(job['id'])
            if not run.get('setup_finished'):
                self._save(job['id'],phase='testing')
                run,setup_status=self._checks(job,project,run,'setup',run['plan']['setup'],cancel_event)
                run=self._save(job['id'],setup_done=setup_status=='passed',setup_finished=True)
                if setup_status!='passed':
                    run=self._save(job['id'],test_status='blocked',tests_done=True,last_error='Setup chưa thành công; test chưa được chạy. Xem log thực tế trong công việc.')
            if not run['tests_done']:
                while True:
                    if run['repair_pending']:
                        feedback='\n\n'.join(' '.join(check['argv'])+'\n'+check['status']+'\n'+check['tail'] for check in run['checks'][-len(run['plan']['tests']):])
                        missing=self._implement(job,payload,project,context,run,cancel_event,feedback=feedback)
                        if missing:
                            return self._blocked(job,'\n'.join(missing['missing_information']))
                        run=self._load(job['id'])
                    self._save(job['id'],phase='testing')
                    run,status=self._checks(job,project,run,'test',run['plan']['tests'],cancel_event)
                    run=self._save(job['id'],test_status=status)
                    if status=='passed' or status=='blocked' or run['fix_round']>=config['max_fix_rounds']:
                        run=self._save(job['id'],tests_done=True)
                        break
                    run=self._save(job['id'],fix_round=run['fix_round']+1,repair_pending=True)
                self.store_event(job,'automation_tests_completed','A01 đã chạy kiểm tra: '+run['test_status']+'.')
            self._guard(job,project,cancel_event,live=True)
            if not run['commit_sha']:
                expected_head=run.get('revision_base_commit') or run['base_commit']
                if not run.get('commit_intent') and self.repository.head(workspace)!=expected_head:
                    return self._blocked(job,'Setup/test đã tạo commit ngoài thao tác A01. Giữ checkout để đối soát, không công bố PR.')
                for path,expected in run.get('code_hashes',{}).items():
                    if context.read([path])[path]['sha256']!=expected:
                        return self._blocked(job,'File script đã thay đổi sau bước soạn code/kiểm tra: '+path)
                status=self.repository.status(workspace)
                unexpected=set(status['tracked'])-set(run['changed_files'])
                if unexpected:
                    return self._blocked(job,'Setup/test đã sửa file ngoài thay đổi được giao: '+', '.join(sorted(unexpected)))
                changed=set(status['tracked'])|set(status['untracked'])
                commit_paths=[path for path in run['changed_files'] if path in changed]
                if not commit_paths and not run.get('commit_intent'):
                    if self.repository.head(workspace)!=expected_head:
                        return self._blocked(job,'Checkout có commit ngoài thao tác A01; cần đối soát trước khi công bố.')
                    if run.get('pr_update_pending') or run.get('revision_pending'):
                        return self._blocked(job,'A01 chưa tạo thay đổi theo yêu cầu sửa script. Cần làm rõ phản hồi, giữ nguyên checkpoint hiện có.')
                    handled=set(run.get('applied_feedback_tokens',[]))|({run['review_token']} if run.get('review_token') else set())
                    run=self._save(job['id'],phase='local_completed' if read_only else 'unchanged',publication='local' if read_only else 'github',pr_draft=False,applied_feedback_tokens=sorted(handled))
                    result=self._result(run)
                    self._save(job['id'],result=result)
                    return result
                self._save(job['id'],phase='committing')
                if not run.get('commit_intent'):
                    patch=self.repository.diff(workspace)
                    for path in sorted(set(commit_paths)&set(status['untracked'])):
                        content=context.read([path])[path]['text']
                        patch+=''.join(difflib.unified_diff([],content.splitlines(keepends=True),fromfile='/dev/null',tofile='b/'+path))
                    run=self._save(job['id'],commit_intent=commit_paths,patch=redact(patch)[:100000])
                commit_paths=run['commit_intent']
                commit=self.repository.commit(workspace,commit_paths,'DW-A01: '+job['title'][:180]+'\n\nOperation: '+job['id'],cancel_event=cancel_event,
                                              before_effect=lambda:self._guard(job,project,cancel_event))
                run=self._save(job['id'],commit_sha=commit,pr_draft=run['test_status']!='passed')
            if self.repository.head(workspace)!=run['commit_sha'] or self.repository.status(workspace)['tracked']:
                return self._blocked(job,'Checkout đã thay đổi sau commit được kiểm tra. Không push nội dung khác với bằng chứng test.')
            if self.store.project(job['project_id']).get('github_mode','read_only')!='read_write':
                self._guard(job,project,cancel_event,live=True)
                if self._remote_started(run):
                    raise ExecutionRevoked('GitHub chỉ đọc; giữ thao tác công bố cũ để đối soát.')
                handled=set(run.get('applied_feedback_tokens',[]))|({run['review_token']} if run.get('review_token') else set())
                run=self._save(job['id'],phase='local_completed',publication='local',revision_pending=False,last_error='',applied_feedback_tokens=sorted(handled))
                result=self._result(run)
                self._save(job['id'],result=result)
                self.store_event(job,'automation_local_completed','A01 đã lưu thay đổi local và kết quả kiểm tra: '+run['test_status']+'.')
                return result
            if not run.get('pushed'):
                self._remote_guard(job,project,cancel_event)
                attempts=dict(run['publication_attempts'])
                if attempts['push']>=3:
                    raise RuntimeError('Push đã đạt giới hạn thử lại; cần đối soát cùng nhánh trước khi tiếp tục.')
                attempts['push']+=1
                run=self._save(job['id'],phase='pushing',remote_effect=True,publication_attempts=attempts)
                self.repository.push(project['repo'],workspace,run['branch'],run['commit_sha'],cancel_event=cancel_event,
                                     before_effect=lambda:self._remote_guard(job,project,cancel_event))
                run=self._save(job['id'],pushed=True)
            if not run['pr_url'] or run.get('pr_update_pending'):
                self._remote_guard(job,project,cancel_event)
                attempts=dict(run['publication_attempts'])
                if attempts['pr']>=3:
                    raise RuntimeError('Tạo PR đã đạt giới hạn thử lại; cần đối soát cùng operation trước khi tiếp tục.')
                attempts['pr']+=1
                run=self._save(job['id'],phase='opening_pr',remote_effect=True,publication_attempts=attempts)
                if not run.get('pr_intent'):
                    body=self._pr_report(run)
                    source=Teamwork.source(job)
                    if source:
                        body+='\n\nRefs #'+str(source['number'])
                    run=self._save(job['id'],pr_intent={'title':'[DW-A01] '+job['title'][:180],'body':body,'draft':run['pr_draft']})
                intent=run['pr_intent']
                if run.get('pr_update_pending'):
                    pr=self.repository.revise_pr(project['repo'],run['pr_number'],run['branch'],run['base_branch'],run['commit_sha'],intent['body'],intent['draft'],job['id'],run['review_token'],
                                                 cancel_event=cancel_event,before_effect=lambda:self._remote_guard(job,project,cancel_event))
                else:
                    pr=self.repository.publish_pr(project['repo'],run['branch'],run['base_branch'],run['commit_sha'],intent['title'],intent['body'],intent['draft'],job['id'],
                                                  cancel_event=cancel_event,before_effect=lambda:self._remote_guard(job,project,cancel_event))
                run=self._save(job['id'],pr_url=pr['url'],pr_number=pr['number'],pr_draft=pr['draft'],pr_update_pending=False,
                               latest_comment_url=pr.get('comment_url'))
            self._guard(job,project,cancel_event,live=True)
            handled=set(run.get('applied_feedback_tokens',[]))|({run['review_token']} if run.get('review_token') else set())
            run=self._save(job['id'],phase='published',publication='github',revision_pending=False,last_error='',applied_feedback_tokens=sorted(handled))
            result=self._result(run)
            self._save(job['id'],result=result)
            self.store_event(job,'automation_pr_created','A01 đã tạo '+('draft PR' if run['pr_draft'] else 'PR')+': '+run['pr_url'])
            return result
        except (SourceChanged,ExecutionRevoked) as error:
            self._save(job['id'],phase='requires_attention' if self._remote_started(self._load(job['id'])) else 'blocked',last_error=redact(str(error)))
            raise
        except Exception as error:
            self._save(job['id'],last_error=redact(str(error))[:2000])
            raise

    def prepare_retry(self,actor,job_id,note):
        run=self._load(job_id)
        if not run:
            return
        self.store.authorize(actor,run['project_id'],('owner','assigner'))
        job=self.store.detail(actor,job_id)['job']
        if job['status'] not in ('needs_input','exception'):
            raise DomainError(409,'Chỉ tiếp tục lần thực thi đang cần bổ sung hoặc có lỗi.')
        if self._remote_started(run):
            if self.store.project(run['project_id']).get('github_mode','read_only')!='read_write':
                raise DomainError(409,'GitHub chỉ đọc; thao tác công bố đã gửi phải được đối soát, không tiếp tục ghi.')
            if not note.strip():
                raise DomainError(422,'Ghi kết quả đối soát nhánh/PR để A01 tiếp tục cùng operation, tránh tạo trùng.')
            current=self.store.project(run['project_id'])
            if current['repo']!=run['repo'] or current['version']!=run['project_version']:
                raise DomainError(409,'Repo hoặc phân công của lần tạo PR đã thay đổi; cần xử lý PR hiện có theo nguồn hiện hành.')
        if run['phase']=='blocked' and (run.get('pr_update_pending') or run.get('revision_pending')) and not run.get('commit_sha') and not run.get('commit_intent'):
            self._save(job_id,clear_result=True,code_done=False,tests_done=False,pending_patch=None,repair_pending=False,
                       revision_feedback=(run.get('revision_feedback','')+'\n\n'+note).strip(),fix_round=0,pr_intent=None,
                       publication_attempts={'push':0,'pr':0},last_error='')
        elif run['remote_effect'] or run.get('commit_sha') or run.get('commit_intent'):
            self._save(job_id,publication_attempts={'push':0,'pr':0},last_error='')
        else:
            self._save(job_id,clear_result=True,code_done=False,tests_done=False,setup_finished=False,pending_patch=None,
                       publication_attempts={'push':0,'pr':0},last_error='')
