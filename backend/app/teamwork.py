"""Deterministic colleague routing, provenance, and handoff receipts."""

import json

from app.issue_content import content_fingerprint
from app.store import DomainError, now, uid


class Teamwork:
    MAX_HOPS = 8
    MAX_REVIEW_ROUNDS = 2
    MAX_AUTOMATION_ANALYSES = 2

    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS handoffs (
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,from_job_id TEXT NOT NULL,to_job_id TEXT,
                target_kind TEXT NOT NULL,target TEXT NOT NULL,status TEXT NOT NULL,
                reason TEXT NOT NULL,outcome TEXT NOT NULL,created_at TEXT NOT NULL,accepted_at TEXT,completed_at TEXT)''')

    @staticmethod
    def provenance(job):
        previous = job['input'].get('collaboration')
        if previous:
            return previous
        return {'root_job_id':job['id'],'root_source_key':job['source_key'],'root_title':job['title'],
                'root_source':job['input'] if job['source_kind']=='github' else None,
                'root_ci':job['input'].get('ci_source'),
                'path':[job['worker_id']],'hops':0,'review_round':0}

    @staticmethod
    def source(job):
        return Teamwork.provenance(job).get('root_source')

    @staticmethod
    def valid(db, project, job, seen=None):
        """Check every dependency, not only the immediately preceding colleague."""
        seen = set() if seen is None else seen
        if job['id'] in seen or len(seen)>Teamwork.MAX_HOPS+1:
            return False
        seen.add(job['id'])
        payload = json.loads(job['input']) if isinstance(job['input'],str) else job['input']
        if payload.get('ci_source'):
            from app.ci_monitor import ci_binding_valid
            if not ci_binding_valid(db,project,payload):
                return False
        completed_same_repo = job['status']=='completed' and (payload.get('project_repo')==project['repo'] or
                              job['source_kind']=='github' and job['source_key'].startswith(project['repo']+'#'))
        if (payload.get('project_version')!=project['version'] and not completed_same_repo) or job['status'] in ('superseded','cancelled','rejected','exception'):
            return False
        latest = db.execute('''SELECT id FROM jobs WHERE project_id=? AND worker_id=? AND source_kind=? AND source_key=?
            ORDER BY created_at DESC LIMIT 1''',(project['id'],job['worker_id'],job['source_kind'],job['source_key'])).fetchone()
        if not latest or latest['id']!=job['id']:
            return False
        appointment = db.execute('SELECT version FROM workers WHERE project_id=? AND id=?',(project['id'],job['worker_id'])).fetchone()
        if not appointment or appointment['version']!=job['role_version'] and job['status']!='completed':
            return False
        if job['source_kind']=='github':
            observation = db.execute('SELECT fingerprint FROM observations WHERE project_id=? AND source_key=?',(project['id'],job['source_key'])).fetchone()
            return bool(observation and observation['fingerprint']==content_fingerprint(payload))
        if job['source_kind']=='handoff':
            origin = db.execute('SELECT * FROM jobs WHERE id=? AND project_id=?',(payload.get('origin_job_id'),project['id'])).fetchone()
            if not origin or origin['status'] not in ('completed','approved'):
                return False
            artifact = db.execute('SELECT id FROM artifacts WHERE job_id=? ORDER BY version DESC LIMIT 1',(origin['id'],)).fetchone()
            if not artifact or artifact['id']!=payload.get('origin_artifact_id'):
                return False
            return Teamwork.valid(db,project,origin,seen)
        return True

    def choose(self, project, job, result, artifact_id, human_approved=False):
        """The model supplies evidence-based outcomes; only policy selects recipients."""
        worker_id = job['worker_id']
        provenance = self.provenance(job)
        decision = result.get('team_decision') or {}
        outcome,reason = decision.get('outcome','ready'),decision.get('reason','').strip()
        reason = reason or 'Bàn giao kết quả theo trách nhiệm đã được phân công.'
        grounded = bool(decision.get('reason','').strip() and result.get('evidence'))
        route = {'kind':'person','target':job['validator'],'task_kind':'review_result','reason':reason,'outcome':outcome}
        task = job['input'].get('task_kind')
        if worker_id=='DW-T01':
            route.update(kind='dw',target='DW-L01',task_kind='test_case_review')
            if human_approved:
                route.update(kind='dw',target='DW-A01',task_kind='automation_implementation',approved_testcase=True,
                             testcase_approval={'kind':'human_review','testcase_job_id':job['id'],'testcase_artifact_id':artifact_id})
        elif worker_id=='DW-T02':
            route.update(kind=project['bug_handoff_kind'],target=project['bug_handoff_target'],task_kind='triage')
        elif worker_id=='DW-M01':
            route.update(kind='dw',target='DW-L01',task_kind='plan_followup')
        elif worker_id=='DW-A01' and result.get('execution',{}).get('test_status') in ('failed','timeout'):
            route.update(kind='dw',target='DW-A02',task_kind='failure_analysis',reason='A01 đã chạy kiểm tra và lưu kết quả lỗi. Cần phân tích bằng chứng thực tế.')
        elif worker_id=='DW-L01' and task=='test_case_review':
            if grounded and outcome=='approve' and job['input'].get('testcase'):
                route.update(kind='dw',target='DW-A01',task_kind='automation_implementation',approved_testcase=True,
                             testcase_approval={'kind':'peer_review','review_job_id':job['id'],'review_artifact_id':artifact_id,
                                                'testcase_job_id':job['input']['testcase']['job_id'],'testcase_artifact_id':job['input']['testcase']['artifact_id']})
            elif grounded and outcome=='revise':
                if provenance['review_round']<self.MAX_REVIEW_ROUNDS:
                    route.update(kind='dw',target='DW-T01',task_kind='test_design',review_round=provenance['review_round']+1)
                else:
                    route['reason']='Đã đạt giới hạn 2 vòng sửa test. '+reason
            else:
                route['reason']='Review chưa đủ căn cứ để chuyển automation. '+reason
        elif worker_id in ('DW-A02','DW-L01') and grounded:
            if outcome=='product_bug':
                route.update(kind='dw',target='DW-T02',task_kind='bug_normalization')
            elif outcome in ('automation_issue','flaky'):
                route.update(kind='dw',target='DW-A01',task_kind='automation_maintenance',automation_maintenance=True)
            elif outcome=='requirements' and worker_id=='DW-L01':
                route.update(kind='dw',target='DW-T01',task_kind='test_design')
        override = project['handoff_routes'].get(worker_id,{'kind':'auto','target':''})
        if override['kind']!='auto':
            route.update(kind=override['kind'],target=override['target'])
            # An explicit colleague still receives a task appropriate to that role.
            if route['kind']=='dw':
                route['task_kind']={'DW-P01':'project_reporting','DW-T01':'test_design','DW-T02':'bug_normalization','DW-L01':'test_case_review' if worker_id=='DW-T01' else 'triage',
                                    'DW-M01':'test_strategy','DW-A02':'failure_analysis','DW-A01':route.get('task_kind') if route.get('approved_testcase') or route.get('automation_maintenance') else 'automation_implementation'}[route['target']]
        if worker_id=='DW-A01' and route['kind']=='dw' and route['target']=='DW-A02':
            execution=result.get('execution') or {}
            analysis_round=job['input'].get('automation_analysis_round',0)
            if execution.get('test_status') in ('failed','timeout') and (type(analysis_round) is not int or not 0<=analysis_round<self.MAX_AUTOMATION_ANALYSES):
                route.update(kind='person',target=job['validator'],
                             reason='Đã đạt giới hạn 2 vòng A02 phân tích và giao A01 sửa; cần người phụ trách xử lý checkpoint '+str(execution.get('pr_url') or execution.get('commit_sha') or job['id'])+'.')
        if route['kind']=='dw' and route['target']=='DW-A01':
            if job['input'].get('approved_testcase'):
                route['approved_testcase']=True
                route.setdefault('testcase_approval',job['input'].get('testcase_approval',{'kind':'human_approved_source','source_job_id':job['id']}))
            if not route.get('approved_testcase') and not route.get('automation_maintenance'):
                route.update(kind='person',target=job['validator'],reason='Test chưa được duyệt hoặc thiếu bằng chứng cho sửa automation. '+reason)
            existing = job['input'].get('automation_job_id')
            if existing:
                execution = job['input'].get('automation_execution') or {}
                round_number = job['input'].get('automation_analysis_round', 0)
                direct_analysis = (worker_id=='DW-A02' and task=='failure_analysis'
                                   and job['input'].get('origin_job_id')==existing
                                   and grounded and outcome=='automation_issue')
                remote_checkpoint = (project.get('github_mode','read_only')=='read_write' and execution.get('phase')=='published'
                              and execution.get('repo')==project['repo']
                              and type(execution.get('pr_number')) is int and execution['pr_number']>0
                              and execution.get('pr_url') and execution.get('branch') and execution.get('commit_sha'))
                local_checkpoint = (project.get('github_mode','read_only')!='read_write'
                                    and execution.get('phase')=='local_completed' and execution.get('publication')=='local'
                                    and execution.get('repo')==project['repo'] and not execution.get('pr_url') and not execution.get('pr_number')
                                    and execution.get('branch') and execution.get('commit_sha'))
                checkpoint = remote_checkpoint or local_checkpoint
                if direct_analysis and checkpoint and type(round_number) is int and 0<=round_number<self.MAX_AUTOMATION_ANALYSES:
                    route.update(resume_automation_job_id=existing, automation_analysis_round=round_number+1,
                                 reason='A02 bàn giao phân tích để A01 sửa trên cùng checkpoint '+str(execution.get('pr_url') or execution['commit_sha'])+'. '+reason)
                else:
                    explanation = ('Đã đạt giới hạn 2 vòng A02 phân tích và giao A01 sửa. '
                                   if type(round_number) is int and round_number>=self.MAX_AUTOMATION_ANALYSES
                                   else 'Cần người phụ trách xác minh phân tích và checkpoint trước khi sửa tiếp. ')
                    route.update(kind='person',target=job['validator'],
                                 reason=explanation+str(execution.get('pr_url') or existing)+'. '+reason)
        if route['kind']=='dw' and route['target']=='DW-T02' and not provenance.get('root_source') and not provenance.get('root_ci'):
            route.update(kind='person',target=job['validator'],reason='Chưa có issue nguồn cụ thể để chuẩn hóa bug. '+reason)
        ci=job['input'].get('ci_source')
        if ci and ci.get('event') not in ('push','schedule','workflow_dispatch') and route['kind'] in ('dw','github'):
            route.update(kind='person',target=job['validator'],reason='Nguồn PR hoặc workflow gián tiếp cần Validator xác minh nguồn code trước khi tự sửa/công bố. '+reason)
        if ci and worker_id=='DW-A02' and outcome=='flaky' and route['kind']=='dw' and route['target']=='DW-A01':
            comparisons=job['input'].get('ci_evidence',{}).get('related_runs',[])
            has_success=any(r.get('status')=='completed' and r.get('conclusion')=='success' and
                            all(r.get(k)==ci.get(k) for k in ('head_sha','head_repo','workflow_id','event','branch')) for r in comparisons)
            if not has_success:
                route.update(kind='person',target=job['validator'],reason='Chưa có lần chạy thành công cùng commit và workflow để đối chiếu giả thuyết flaky. '+reason)
        if ci and ci.get('head_repo','').casefold()!=project['repo'].casefold() and route['kind'] in ('dw','github'):
            route.update(kind='person',target=job['validator'],reason='Run từ fork cần người phụ trách xác minh trước khi sửa repo hoặc công bố bug. '+reason)
        if route['kind']=='dw':
            revisiting = route['target'] in provenance['path']
            review_cycle = task=='test_case_review' and outcome=='revise' and route['target']=='DW-T01' and route.get('review_round',99)<=self.MAX_REVIEW_ROUNDS
            design_cycle = worker_id=='DW-T01' and route['target']=='DW-L01' and task=='test_design' and provenance['review_round']<=self.MAX_REVIEW_ROUNDS
            analysis_round = job['input'].get('automation_analysis_round',0)
            analysis_cycle = (worker_id=='DW-A01' and route['target']=='DW-A02'
                              and (result.get('execution',{}).get('phase')=='published' and result.get('execution',{}).get('pr_url')
                                   or project.get('github_mode','read_only')!='read_write'
                                   and result.get('execution',{}).get('phase')=='local_completed'
                                   and result.get('execution',{}).get('publication')=='local')
                              and type(analysis_round) is int and 0<=analysis_round<self.MAX_AUTOMATION_ANALYSES)
            revision_cycle = bool(route.get('resume_automation_job_id'))
            if provenance['hops']>=self.MAX_HOPS or revisiting and not (review_cycle or design_cycle or analysis_cycle or revision_cycle):
                route.update(kind='person',target=job['validator'],reason='Chuỗi bàn giao đã chạm giới hạn hoặc có vòng lặp. '+route['reason'])
        if route['kind']!='dw' or route['target']!='DW-A01':
            route.pop('resume_automation_job_id',None)
            route.pop('automation_analysis_round',None)
        if route['kind']=='github' and project.get('github_mode','read_only')!='read_write':
            route.update(kind='person',target=job['validator'],reason='GitHub chỉ đọc; chuyển bàn giao tới người phụ trách nội bộ. '+route['reason'])
        return route

    def payload(self, job, result, artifact_id, route):
        provenance = dict(self.provenance(job))
        provenance.update(path=[*provenance['path'],route['target']],hops=provenance['hops']+1,review_round=route.get('review_round',provenance['review_round']))
        source = provenance.get('root_source')
        original = source['body'] if source else job['input'].get('body','')
        testcase = job['input'].get('testcase')
        if job['worker_id']=='DW-T01':
            testcase={'job_id':job['id'],'artifact_id':artifact_id,'markdown':result['markdown']}
        body = result['markdown']
        if route.get('approved_testcase') and testcase:
            body = testcase['markdown']+'\n\n## Kết quả review\n'+result['markdown']
        labels={'test_case_review':'Rà soát test case','test_design':'Thiết kế test','automation_implementation':'Soạn automation',
                'automation_maintenance':'Bảo trì automation','bug_normalization':'Chuẩn hóa bug','triage':'Triage',
                'test_strategy':'Chiến lược kiểm thử','failure_analysis':'Phân tích test fail','plan_followup':'Điều phối kế hoạch test','review_result':'Rà soát kết quả'}
        root_title=provenance.get('root_title') or (source['title'] if source else job['title'])
        return {'title':labels.get(route['task_kind'],'Xử lý công việc')+' — '+root_title[:190], 'body':body, 'requirements':original,
                'number':source['number'] if source else None,'url':job['source_url'],'source_url':job['source_url'],
                'task_kind':route['task_kind'],'origin_job_id':job['id'],'origin_artifact_id':artifact_id,
                'collaboration':provenance,'testcase':testcase,'source_evidence':result['evidence'],
                'handoff_reason':route['reason'],'source_kind':'handoff',
                'approved_testcase':route.get('approved_testcase',False),'testcase_approval':route.get('testcase_approval'),
                'automation_maintenance':route.get('automation_maintenance',False),
                'automation_execution':result.get('execution') or job['input'].get('automation_execution'),
                'automation_job_id':job['id'] if job['worker_id']=='DW-A01' and result.get('execution') else job['input'].get('automation_job_id'),
                'automation_analysis_round':job['input'].get('automation_analysis_round',0),
                'ci_source':job['input'].get('ci_source'),'ci_evidence':job['input'].get('ci_evidence'),
                'autonomy':{'background_only':True,'team_workflow':True,'project_version':job['input']['project_version'],
                            'publish_bug':route['target']=='DW-T02'}}

    def record(self, db, delivery, job, followup_id, route):
        external = delivery['target_kind']=='github'
        db.execute('''INSERT OR IGNORE INTO handoffs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                   (delivery['id'],job['project_id'],job['id'],followup_id,delivery['target_kind'],delivery['target'],
                    'delivered' if external else 'received',route.get('reason','Bàn giao theo phân công.'),route.get('outcome','ready'),now(),None,None))
        self.store.audit(db,job['project_id'],followup_id or job['id'],job['worker_id'],'handoff_received',
                         {'target':delivery['target'],'target_kind':delivery['target_kind'],'message':'Đã gửi vào hộp việc của '+delivery['target']+'.','receipt_id':delivery['id']})

    def started(self, job_id):
        with self.store.transaction() as db:
            for receipt in db.execute("SELECT * FROM handoffs WHERE to_job_id=? AND status='received'",(job_id,)).fetchall():
                db.execute("UPDATE handoffs SET status='working',accepted_at=? WHERE id=?",(now(),receipt['id']))
                self.store.audit(db,receipt['project_id'],job_id,receipt['target'],'handoff_accepted',{'message':receipt['target']+' đã nhận và bắt đầu xử lý.','receipt_id':receipt['id']})

    def finished(self, db, job_id):
        db.execute("UPDATE handoffs SET status='completed',completed_at=? WHERE to_job_id=? AND status IN ('received','working')",(now(),job_id))

    def receipts(self, actor, project_id=None, job_id=None):
        if project_id:
            self.store.authorize(actor,project_id)
        with self.store.transaction() as db:
            rows = db.execute('''SELECT h.*,p.name AS project_name,j.worker_id AS from_worker_id,j.title,j.source_url,u.name AS recipient_name
                FROM handoffs h JOIN projects p ON p.id=h.project_id JOIN jobs j ON j.id=h.from_job_id
                LEFT JOIN users u ON h.target_kind='person' AND u.id=h.target ORDER BY h.created_at DESC LIMIT 1000''').fetchall()
        items=[dict(row) for row in rows if ('*' in actor['projects'] or row['project_id'] in actor['projects']) and
               (not project_id or row['project_id']==project_id) and (not job_id or job_id in (row['from_job_id'],row['to_job_id']))]
        for item in items:
            item['recipient_name']=item['recipient_name'] or item['target']
        return {'items':items,'pending_count':sum(i['status'] in ('received','working') for i in items)}

    def receipt_action(self, actor, receipt_id, action, note=''):
        with self.store.transaction() as db:
            receipt = self.store.unpack(db.execute('SELECT * FROM handoffs WHERE id=?',(receipt_id,)).fetchone())
            self.store.authorize(actor,receipt['project_id'])
            if receipt['target_kind']!='person' or actor['id']!=receipt['target'] and not set(actor['roles']).intersection({'owner','assigner'}):
                raise DomainError(403,'Chỉ người nhận hoặc người quản lý dự án được cập nhật bàn giao nội bộ.')
            project=self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?',(receipt['project_id'],)).fetchone())
            job=db.execute('SELECT * FROM jobs WHERE id=?',(receipt['from_job_id'],)).fetchone()
            if not self.valid(db,project,job) or receipt['status'] not in ('received','working'):
                raise DomainError(409,'Bàn giao đã kết thúc hoặc nguồn đã thay đổi. Tải lại danh sách.')
            if action=='accept':
                db.execute("UPDATE handoffs SET status='working',accepted_at=COALESCE(accepted_at,?) WHERE id=?",(now(),receipt_id))
            elif action=='revise' and note.strip() and job['worker_id']=='DW-A01':
                source_payload=json.loads(job['input'])
                appointment=db.execute('SELECT version,state FROM workers WHERE project_id=? AND id=?',(project['id'],'DW-A01')).fetchone()
                if source_payload.get('project_version')!=project['version'] or job['role_version']!=appointment['version'] or appointment['state']!='active':
                    raise DomainError(409,'Cấu hình hoặc bổ nhiệm đã thay đổi. Cần xử lý phản hồi theo phân công hiện hành.')
                if job['status']!='completed':
                    raise DomainError(409,'A01 đang xử lý hoặc chưa hoàn tất bàn giao. Tải lại công việc trước khi yêu cầu sửa.')
                db.execute('INSERT INTO automation_feedback(id,job_id,receipt_id,reviewer,note,created_at) VALUES(?,?,?,?,?,?)',(uid(),job['id'],receipt_id,actor['id'],note,now()))
                source_payload.setdefault('autonomy',{}).pop('pr_review_feedback_id',None)
                db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(source_payload,ensure_ascii=False),job['id']))
                db.execute("UPDATE jobs SET status='queued',claim_token=NULL,feedback=?,error='',due_at=NULL,retry_at=NULL,auto_failures=0,updated_at=? WHERE id=?",(note,now(),job['id']))
                db.execute("UPDATE handoffs SET status='returned',completed_at=? WHERE id=?",(now(),receipt_id))
            elif action=='complete' and note.strip():
                db.execute("UPDATE handoffs SET status='completed',accepted_at=COALESCE(accepted_at,?),completed_at=? WHERE id=?",(now(),now(),receipt_id))
            else:
                raise DomainError(422,'Ghi kết quả xử lý trước khi hoàn tất bàn giao.')
            self.store.audit(db,receipt['project_id'],receipt['from_job_id'],actor['id'],'handoff_accepted' if action=='accept' else 'handoff_revision_requested' if action=='revise' else 'handoff_finished',
                             {'message':actor['id']+(' đã tiếp nhận bàn giao.' if action=='accept' else ' đã yêu cầu A01 sửa script trên cùng phần việc.' if action=='revise' else ' đã hoàn tất phần việc nhận bàn giao.'),'note':note,'receipt_id':receipt_id})

    def reconcile(self, project):
        with self.store.transaction() as db:
            rows=db.execute("SELECT * FROM handoffs WHERE project_id=? AND status IN ('received','working')",(project['id'],)).fetchall()
            for receipt in rows:
                job=db.execute('SELECT * FROM jobs WHERE id=?',(receipt['from_job_id'],)).fetchone()
                if not job or not self.valid(db,project,job):
                    db.execute("UPDATE handoffs SET status='cancelled',completed_at=? WHERE id=?",(now(),receipt['id']))
                    continue
                if receipt['target_kind']!='dw':
                    continue
                child=db.execute('SELECT * FROM jobs WHERE id=?',(receipt['to_job_id'],)).fetchone()
                target=db.execute('SELECT * FROM workers WHERE project_id=? AND id=?',(project['id'],receipt['target'])).fetchone()
                if not child or child['status']!='superseded' or not target or target['state']!='active':
                    continue
                child_payload=json.loads(child['input'])
                if child['role_version']==target['version'] and child_payload.get('project_version')==project['version']:
                    continue  # Supersession for another reason is not a new appointment.
                delivery=db.execute('SELECT * FROM deliveries WHERE id=? AND state=\'completed\'',(receipt['id'],)).fetchone()
                if not delivery:
                    continue
                attempted=db.execute('''SELECT id FROM deliveries WHERE job_id=? AND (attempts>0 OR state IN ('applying','confirmed','requires_attention'))
                    ORDER BY created_at DESC LIMIT 1''',(child['id'],)).fetchone()
                if not attempted and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_runs'").fetchone():
                    execution=db.execute('SELECT * FROM automation_runs WHERE job_id=?',(child['id'],)).fetchone()
                    state=json.loads(execution['state']) if execution else {}
                    if execution and (execution['remote_effect'] or any(state.get('publication_attempts',{}).values()) or state.get('pushed') or state.get('pr_url')):
                        attempted={'id':execution['job_id']}
                if attempted:
                    reason='Phần việc đã gửi thao tác trước khi đổi phân công. Cần đối soát '+attempted['id']+'; hệ thống giữ nguyên kết quả, không gửi lặp.'
                    db.execute("UPDATE handoffs SET status='cancelled',completed_at=? WHERE id=?",(now(),receipt['id']))
                    db.execute('INSERT OR IGNORE INTO handoffs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (receipt['id']+'-reconcile',project['id'],job['id'],None,'person',target['validator'],'received',reason,'unknown',now(),None,None))
                    self.store.audit(db,project['id'],child['id'],'team-office','delivery_blocked',{'message':reason,'operation_id':attempted['id']})
                    continue
                payload=json.loads(delivery['handoff_payload'])
                if not payload:
                    continue
                payload.setdefault('autonomy',{})['project_version']=project['version']
                renewed=self.store.enqueue_in_transaction(db,project['id'],receipt['target'],payload['title'],payload,'handoff',
                                                          child['source_key'],delivery['artifact_id']+':'+str(project['version'])+':'+str(target['version']),
                                                          job['source_url'],job['worker_id'],expected_version=project['version'],expected_worker_version=target['version'])
                db.execute("UPDATE handoffs SET to_job_id=?,status='received',accepted_at=NULL,completed_at=NULL WHERE id=?",(renewed['id'],receipt['id']))
                self.store.audit(db,project['id'],renewed['id'],'team-office','handoff_renewed',{'receipt_id':receipt['id'],'message':'Đã chuyển tiếp phần việc chưa hoàn tất theo phân công hiện tại, giữ nguyên kết quả đã công bố.'})
