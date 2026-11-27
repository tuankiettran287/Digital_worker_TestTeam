"""Durable human notifications. Audit records never select arbitrary mailboxes."""

from datetime import datetime,timedelta,timezone
import json
import os
import threading

from app.connectors import GitHubClient,redact
from app.mail_transport import (MailConfig,MailTransport,MailUnavailable,MailUncertain,
                                MailDeliveryError,build_message)
from app.store import DomainError,digest,now,uid


class _Revoked(RuntimeError): pass


class EmailNotifications:
    def __init__(self,store,transport=None,config=None,github=None):
        self.store=store
        self.github=github if github is not None else GitHubClient()
        self.config_error=''
        try:
            self.config=config or MailConfig.from_env()
            self.requested_mode=self.config.mode
        except ValueError:
            self.config=MailConfig(); self.config_error='Cấu hình Gmail chưa đầy đủ hoặc không hợp lệ.'
            requested=os.getenv('DW_MAIL_MODE','disabled').strip().lower()
            self.requested_mode=requested if requested in ('gmail_mcp','gmail','spool','disabled') else 'invalid'
        self.transport=transport or MailTransport(self.config)
        self.lock=threading.Lock()
        with store.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS email_outbox (
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,audit_id INTEGER NOT NULL,job_id TEXT,
                recipient TEXT NOT NULL,binding TEXT NOT NULL,subject TEXT NOT NULL,body TEXT NOT NULL,
                state TEXT NOT NULL,address TEXT NOT NULL DEFAULT '',attempts INTEGER NOT NULL DEFAULT 0,
                lease_until TEXT,next_attempt TEXT,last_error TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,
                UNIQUE(audit_id,recipient))''')
            db.execute('CREATE TABLE IF NOT EXISTS email_cursor(id INTEGER PRIMARY KEY CHECK(id=1),position INTEGER NOT NULL)')
            db.execute('INSERT OR IGNORE INTO email_cursor VALUES(1,0)')
            columns={r['name'] for r in db.execute('PRAGMA table_info(email_outbox)')}
            for name in ('claim_token','checked_at','intent_id','delivery_mode','delivery_sender',
                         'ledger_key','pinned_ledger','gmail_message_id'):
                if name not in columns: db.execute(f"ALTER TABLE email_outbox ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")

    def _ledger_key(self):
        if self.config.mode != 'gmail_mcp':
            return ''
        path=os.path.normcase(str(self.config.mcp_ledger_directory.resolve()))
        return digest(json.dumps([self.config.sender,path]))

    @staticmethod
    def _message(row,sender,address):
        return build_message(sender,address,row['subject'],row['body'],'<dw-'+row['id']+'@digital-worker.local>',
                             date=datetime.fromisoformat(row['created_at']))

    @staticmethod
    def _gmail_ack(result,message):
        from app.gmail_mcp_transport import valid_gmail_id
        if (result.get('status') != 'accepted' or result.get('message_id') != str(message['Message-ID'])
                or not valid_gmail_id(result.get('gmail_message_id'))):
            raise MailUncertain('Thiếu biên nhận Gmail cho đúng thư đã yêu cầu gửi.')
        return result['gmail_message_id']

    def _targets(self,db,event,job,detail):
        if job and job['source_kind']=='sample': return []
        action=event['action']
        if action=='handoff_received':
            receipt=db.execute('SELECT * FROM handoffs WHERE id=?',(detail.get('receipt_id'),)).fetchone()
            if receipt and receipt['target_kind']=='person' and receipt['status'] in ('received','working'):
                return [(receipt['target'],{'kind':'receipt','id':receipt['id']})]
        if job:
            status=job['status']
            if action in ('draft_created','automation_blocked') and status in ('needs_input','awaiting_review'):
                return [(job['validator'],{'kind':'job','id':job['id'],'status':status})]
            if (action in ('work_exception','source_conflict') and status=='exception' or
                    action=='delivery_failed' and detail.get('will_retry') is False or action=='delivery_blocked' and status=='awaiting_delivery'):
                return [(job['validator'],{'kind':'job','id':job['id'],'status':status})]
            if action in ('github_pr_approved','github_pr_merged','github_pr_closed'):
                return [(job['validator'],{'kind':'job','id':job['id']})]
            if action=='review_escalated':
                worker=db.execute('SELECT * FROM workers WHERE project_id=? AND id=?',(job['project_id'],job['worker_id'])).fetchone()
                recipient=detail.get('recipient')
                if recipient in (worker['validator'],worker['backup_validator'],worker['work_assigner']):
                    return [(recipient,{'kind':'escalation','id':job['id'],'stage':detail.get('stage')})]
        if action.startswith('case_') and detail.get('case_id'):
            case=db.execute('SELECT * FROM work_cases WHERE id=? AND project_id=?',(detail['case_id'],event['project_id'])).fetchone()
            if case and action in ('case_attention','case_ready_for_verification','case_verified'):
                expected={'case_ready_for_verification':'awaiting_verification','case_verified':'verified'}.get(action)
                if expected and case['state']!=expected or detail.get('state',case['state'])!=case['state'] or detail.get('revision',case['revision'])!=case['revision']: return []
                recipient=dict(case).get('assignee') or case['owner']
                return [(recipient,{'kind':'case','id':case['id'],'state':case['state'],'revision':case['revision']})]
        if action=='discovery_error':
            current=db.execute('SELECT last_error FROM projects WHERE id=?',(event['project_id'],)).fetchone()
            if not current or not current['last_error'] or current['last_error']!=detail.get('message'): return []
            targets={r[0] for r in db.execute("SELECT technical_owner FROM workers WHERE project_id=? AND state='active'",(event['project_id'],)) if r[0]}
            return [(person,{'kind':'technical','id':event['project_id'],'error':detail['message']}) for person in targets]
        return []

    def _collect_event(self,db,event):
                job_row=db.execute('SELECT * FROM jobs WHERE id=?',(event['job_id'],)).fetchone() if event['job_id'] else None
                job=self.store.unpack(job_row) if job_row else None
                detail=json.loads(event['detail'])
                project=db.execute('SELECT name,repo FROM projects WHERE id=?',(event['project_id'],)).fetchone()
                if not project: return
                artifact=db.execute('SELECT id,result,version FROM artifacts WHERE job_id=? ORDER BY version DESC LIMIT 1',(job['id'],)).fetchone() if job else None
                result=json.loads(artifact['result']) if artifact else {}
                for recipient,binding in self._targets(db,event,job,detail):
                    if not recipient: continue
                    category='input' if event['action'] in ('draft_created','automation_blocked') else event['action']
                    if category=='input': binding['artifact_id']=artifact['id'] if artifact else None
                    proposed={'recipient':recipient,'project_id':event['project_id'],'job_id':job['id'] if job else None,'binding':json.dumps(binding)}
                    if not self._valid(db,proposed): continue
                    key=digest(json.dumps([event['project_id'],job['id'] if job else None,category,
                        artifact['version'] if artifact and category=='input' else event['id'],recipient]))
                    subject=redact('[DW] '+project['name']+' — '+('Cần bổ sung' if job and job['status']=='needs_input' else 'Cần xử lý / có kết quả'))[:200]
                    source=job['source_url'] if job else ''
                    if source and not source.casefold().startswith(('https://github.com/'+project['repo']+'/').casefold()): source=''
                    body='\n'.join([
                        'Dự án: '+project['name'],'Người được phân công: '+recipient,
                        'Thành viên: '+(job['worker_id'] if job else 'Văn phòng đội ngũ'),
                        'Công việc: '+(job['title'] if job else 'Theo dõi dự án'),
                        'Mã việc: '+(job['id'] if job else '—'),
                        'Mã phiên bản: '+(artifact['id'] if artifact else '—'),
                        'Mã bàn giao: '+str(detail.get('receipt_id','—')),
                        'Sự kiện: '+event['action'],'Nội dung: '+str(detail.get('message') or detail.get('error') or result.get('summary') or ''),
                        'Cần bổ sung: '+'; '.join(result.get('missing_information',[])),
                        'Nguồn: '+(source or 'Tham chiếu CLI bên dưới'),
                        '\nKết quả / bằng chứng (nội dung nguồn cần đối chiếu):',str(result.get('markdown',''))[:16000],
                        '\n'.join([*result.get('evidence',[]),*detail.get('evidence',[])])[:4000],
                        '\nBước tiếp theo: cập nhật dữ kiện trong GitHub Issue hoặc gửi PR review theo nguồn nêu trên.',
                        'Vận hành nội bộ: python -m app.worker_cli --actor '+recipient+' status',
                        ('Tiếp nhận bàn giao: python -m app.worker_cli --actor '+recipient+' receipt --id '+detail['receipt_id']+' --action accept') if detail.get('receipt_id') else '',
                        ('Hoàn tất bàn giao: python -m app.worker_cli --actor '+recipient+' receipt --id '+detail['receipt_id']+' --action complete --note "Kết quả đã đối chiếu"') if detail.get('receipt_id') else '',
                        ('Bổ sung và chạy lại: python -m app.worker_cli --actor '+recipient+' retry-job --id '+job['id']+' --note "Nội dung bổ sung"') if job and job['status']=='needs_input' else '',
                        'Hồ sơ: '+str(detail.get('case_id','')),
                        'Mail thông báo không xác nhận vấn đề đã được giải quyết.'])
                    db.execute('''INSERT OR IGNORE INTO email_outbox(id,project_id,audit_id,job_id,recipient,binding,subject,body,state,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?)''',(key,event['project_id'],event['id'],job['id'] if job else None,recipient,
                        json.dumps(binding),subject,redact(body)[:32000],'queued',now()))
                    # A cancelled request never reached DATA. If the same
                    # accountable recipient returns, the current binding may
                    # reactivate it; accepted/spooled/uncertain rows stay frozen.
                    db.execute("""UPDATE email_outbox SET state='queued',binding=?,subject=?,body=?,attempts=0,
                               claim_token='',lease_until=NULL,next_attempt=NULL,last_error=''
                               WHERE id=? AND state='cancelled'""",
                               (json.dumps(binding),subject,redact(body)[:32000],key))

    def collect(self):
        with self.store.transaction() as db:
            cursor=db.execute('SELECT position FROM email_cursor WHERE id=1').fetchone()[0]
            events=db.execute('SELECT * FROM audit WHERE id>? ORDER BY id LIMIT 500',(cursor,)).fetchall()
            for event in events: self._collect_event(db,event)
            if events: db.execute('UPDATE email_cursor SET position=? WHERE id=1',(events[-1]['id'],))

    def _valid(self,db,row):
        if row['job_id']:
            source=db.execute('SELECT source_kind,input FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
            if source and source['source_kind']=='sample': return None
            project=db.execute('SELECT repo FROM projects WHERE id=?',(row['project_id'],)).fetchone()
            # Completed jobs survive project reconfiguration. Their evidence
            # must never be authorized by an unrelated replacement repository.
            if not source or not project or json.loads(source['input']).get('project_repo')!=project['repo']:
                return None
        user=db.execute('SELECT * FROM users WHERE id=?',(row['recipient'],)).fetchone()
        if not user: return None
        user=self.store.unpack(user)
        if '*' not in user['projects'] and row['project_id'] not in user['projects']: return None
        binding=json.loads(row['binding']); kind=binding['kind']
        if kind=='receipt':
            receipt=db.execute('SELECT * FROM handoffs WHERE id=?',(binding['id'],)).fetchone()
            valid=receipt and receipt['target']==row['recipient'] and receipt['status'] in ('received','working')
            if valid:
                from app.teamwork import Teamwork
                project=self.store.unpack(db.execute('SELECT * FROM projects WHERE id=?',(row['project_id'],)).fetchone())
                origin=db.execute('SELECT * FROM jobs WHERE id=?',(receipt['from_job_id'],)).fetchone()
                valid=bool(origin and Teamwork.valid(db,project,origin))
        elif kind=='case':
            from app.work_cases import WorkCases
            WorkCases.reconcile_in_transaction(self.store,db,row['project_id'])
            case=db.execute('SELECT * FROM work_cases WHERE id=?',(binding['id'],)).fetchone()
            valid=case and not dict(case).get('merged_into') and case['state']==binding['state'] and case['revision']==binding['revision']
            valid=valid and row['recipient']==(dict(case).get('assignee') or case['owner'])
        elif kind=='technical':
            valid=db.execute("SELECT 1 FROM workers WHERE project_id=? AND state='active' AND technical_owner=?",(row['project_id'],row['recipient'])).fetchone()
            project=db.execute('SELECT last_error FROM projects WHERE id=?',(row['project_id'],)).fetchone()
            valid=valid and project and project['last_error'] and project['last_error']==binding.get('error')
        else:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(binding['id'],)).fetchone()
            valid=job and job['status'] not in ('superseded','cancelled','rejected')
            if kind=='escalation':
                worker=db.execute('SELECT * FROM workers WHERE project_id=? AND id=?',(row['project_id'],job['worker_id'])).fetchone() if job else None
                valid=valid and worker and job['status'] in ('awaiting_review','needs_input') and job['escalated']==binding['stage'] and row['recipient'] in (worker['validator'],worker['backup_validator'],worker['work_assigner'])
            else: valid=valid and job['validator']==row['recipient'] and ('status' not in binding or job['status']==binding['status'])
            if valid and 'artifact_id' in binding:
                artifact=db.execute('SELECT id FROM artifacts WHERE job_id=? ORDER BY version DESC LIMIT 1',(binding['id'],)).fetchone()
                valid=(artifact['id'] if artifact else None)==binding['artifact_id']
        return user if valid else None

    def _before_data(self,message_id,address,claim_token):
        revoked=False
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM email_outbox WHERE id=?',(message_id,)).fetchone()
            if not row or row['claim_token']!=claim_token or row['state']!='claimed': raise _Revoked('Claim mail đã thay đổi.')
            user=self._valid(db,row)
            if not user or user['email']!=address:
                db.execute("UPDATE email_outbox SET state=?,claim_token='',lease_until=NULL,last_error='Phân công hoặc email đã thay đổi.' WHERE id=?",
                           ('queued' if user else 'cancelled',message_id))
                if not user:
                    event=db.execute('SELECT * FROM audit WHERE id=?',(row['audit_id'],)).fetchone()
                    if event: self._collect_event(db,event)
                revoked=True
            else:
                project=db.execute('SELECT repo FROM projects WHERE id=?',(row['project_id'],)).fetchone()
                repo=project['repo'] if project else ''
                login=user['github_login']
        if revoked: raise _Revoked('Mail đã thu hồi.')

        # GitHub I/O must not hold the SQLite writer lock. No cached allowlist,
        # public visibility or local admin role can substitute for membership.
        try:
            allowed=bool(repo and login) and self.github.is_collaborator(repo,login) is True
        except Exception:
            allowed=False
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM email_outbox WHERE id=?',(message_id,)).fetchone()
            if not row or row['claim_token']!=claim_token or row['state']!='claimed':
                raise _Revoked('Claim mail đã thay đổi.')
            user=self._valid(db,row)
            project=db.execute('SELECT repo FROM projects WHERE id=?',(row['project_id'],)).fetchone()
            changed=not user or user['email']!=address or not project or project['repo']!=repo or user['github_login']!=login
            if changed:
                db.execute("UPDATE email_outbox SET state=?,claim_token='',lease_until=NULL,last_error='Phân công, repo hoặc tài khoản nhận đã thay đổi.' WHERE id=?",
                           ('queued' if user else 'cancelled',message_id))
                if not user:
                    event=db.execute('SELECT * FROM audit WHERE id=?',(row['audit_id'],)).fetchone()
                    if event: self._collect_event(db,event)
                revoked=True
            elif not allowed:
                retry=(datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat()
                db.execute("""UPDATE email_outbox SET state='waiting_membership',claim_token='',lease_until=NULL,
                           next_attempt=?,attempts=MAX(0,attempts-1),last_error='Chưa xác minh được người nhận là thành viên repo GitHub của dự án.' WHERE id=?""",
                           (retry,message_id))
                revoked=True
            else:
                db.execute("UPDATE email_outbox SET state='sending' WHERE id=?",(message_id,))
        if revoked: raise _Revoked('Mail chờ phân công hoặc quyền GitHub hợp lệ.')

    def tick(self):
        if not self.lock.acquire(blocking=False): return
        try:
            self.collect()
            with self.store.transaction() as db:
                db.execute("UPDATE email_outbox SET state='uncertain',last_error='Gián đoạn sau intent DATA; cần đối soát.',lease_until=NULL WHERE state='sending' AND lease_until<?",(now(),))
                db.execute("UPDATE email_outbox SET state='queued',claim_token='',lease_until=NULL WHERE state='claimed' AND lease_until<?",(now(),))
                rows=[dict(r) for r in db.execute("SELECT * FROM email_outbox WHERE state IN ('queued','waiting_address','waiting_configuration','waiting_membership') AND (next_attempt IS NULL OR next_attempt<=?) ORDER BY checked_at,created_at LIMIT 20",(now(),))]
            for candidate in rows:
                with self.store.transaction() as db:
                    row=db.execute('SELECT * FROM email_outbox WHERE id=?',(candidate['id'],)).fetchone()
                    if row['state'] not in ('queued','waiting_address','waiting_configuration','waiting_membership'): continue
                    user=self._valid(db,row)
                    if not user:
                        db.execute("UPDATE email_outbox SET state='cancelled',checked_at=?,last_error='Không còn phân công hợp lệ.' WHERE id=?",(now(),row['id']))
                        event=db.execute('SELECT * FROM audit WHERE id=?',(row['audit_id'],)).fetchone()
                        if event: self._collect_event(db,event)
                        continue
                    configured = (self.config.mode!='disabled' and not self.config.mcp_configuration_error()
                                  and (not row['pinned_ledger'] or row['pinned_ledger']==self._ledger_key()))
                    state='waiting_address' if not user['email'] else 'waiting_configuration' if not configured else 'claimed'
                    lease=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat() if state=='claimed' else None
                    token=uid() if state=='claimed' else ''
                    db.execute('UPDATE email_outbox SET state=?,address=?,lease_until=?,claim_token=?,checked_at=?,attempts=attempts+? WHERE id=?',
                               (state,user['email'],lease,token,now(),int(state=='claimed'),row['id']))
                    if state=='claimed':
                        db.execute('UPDATE email_outbox SET intent_id=?,delivery_mode=?,delivery_sender=?,ledger_key=? WHERE id=?',
                                   (token,self.config.mode,self.config.sender,self._ledger_key(),row['id']))
                    address=user['email']
                if state!='claimed': continue
                try:
                    message=self._message(row,self.config.sender,address)
                    result=self.transport.send(message,address,before_data=lambda message_id=row['id'],address=address,claim_token=token:self._before_data(message_id,address,claim_token))
                    if result.get('status') not in ('accepted','spooled'): raise MailUncertain('Kết quả transport chưa rõ.')
                    gmail_id=self._gmail_ack(result,message) if self.config.mode=='gmail_mcp' else ''
                    with self.store.transaction() as db:
                        db.execute("""UPDATE email_outbox SET state=?,gmail_message_id=?,lease_until=NULL,claim_token='',
                                   last_error='' WHERE id=? AND claim_token=? AND state IN ('claimed','sending')""",
                                   (result['status'],gmail_id,row['id'],token))
                except _Revoked: pass
                except Exception as error:
                    with self.store.transaction() as db:
                        current=db.execute('SELECT * FROM email_outbox WHERE id=?',(row['id'],)).fetchone()
                        if current['claim_token']!=token or current['state'] not in ('claimed','sending'): continue
                        uncertain=isinstance(error,MailUncertain) or current['state']=='sending' and not isinstance(error,(MailDeliveryError,MailUnavailable))
                        retryable=isinstance(error,MailDeliveryError) and error.retryable and current['attempts']<3
                        failure='uncertain' if uncertain else 'waiting_configuration' if isinstance(error,MailUnavailable) else 'queued' if retryable else 'failed'
                        retry=(datetime.now(timezone.utc)+timedelta(seconds=30*4**max(0,current['attempts']-1))).isoformat() if retryable else None
                        if isinstance(error,MailUnavailable):
                            retry=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
                        db.execute('UPDATE email_outbox SET state=?,claim_token=\'\',lease_until=NULL,next_attempt=?,last_error=? WHERE id=? AND claim_token=?',
                                   (failure,retry,'Chưa rõ kết quả DATA; cần đối soát.' if uncertain else 'Không gửi được mail; kiểm tra cấu hình và transport.',row['id'],token))
        finally: self.lock.release()

    def status(self,actor=None):
        with self.store.transaction() as db:
            rows=[dict(r) for r in db.execute('SELECT id,project_id,recipient,state,attempts,last_error,created_at,gmail_message_id FROM email_outbox ORDER BY created_at')]
        if actor: rows=[r for r in rows if '*' in actor['projects'] or r['project_id'] in actor['projects']]
        return {'mode':self.config.mode,'requested_mode':self.requested_mode,
                'configuration_error':self.config_error or self.config.mcp_configuration_error(),
                'counts':{s:sum(r['state']==s for r in rows) for s in {r['state'] for r in rows}},'items':rows[-100:]}

    def reconcile(self,actor,message_id,note):
        if not isinstance(note,str) or not note.strip():
            raise DomainError(422,'Cần ghi chú đối soát Gmail.')
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM email_outbox WHERE id=?',(message_id,)).fetchone()
            if not row:
                raise DomainError(404,'Không tìm thấy mail.')
            self.store.authorize(actor,row['project_id'],('owner','technical'))
            if row['state']!='uncertain' or row['delivery_mode']!='gmail_mcp' or row['ledger_key']!=self._ledger_key():
                raise DomainError(409,'Cần mail Gmail MCP chưa rõ kết quả và đúng tài khoản/sổ gửi ban đầu.')
        # Compare the exact historic MIME, including its original address and date.
        # No transport operation that can submit a new message is called here.
        try:
            message=self._message(row,row['delivery_sender'],row['address'])
            result=self.transport.receipt(message,row['address'])
            gmail_id=self._gmail_ack(result,message)
        except (MailUnavailable,MailUncertain,MailDeliveryError,ValueError):
            raise DomainError(409,'Chưa xác nhận được biên nhận cho thư này trong sổ gửi Gmail.') from None
        with self.store.transaction() as db:
            updated=db.execute("""UPDATE email_outbox SET state='accepted',gmail_message_id=?,lease_until=NULL,
                                claim_token='',next_attempt=NULL,last_error=''
                                WHERE id=? AND state='uncertain' AND intent_id=?""",(gmail_id,message_id,row['intent_id']))
            if updated.rowcount!=1:
                raise DomainError(409,'Lần gửi đã thay đổi trong khi đối soát.')
            self.store.audit(db,row['project_id'],row['job_id'],actor['id'],'mail_reconciled',
                             {'mail_id':message_id,'gmail_message_id':gmail_id,'note':redact(note)})

    def retry(self,actor,message_id,note,*,confirmed_not_sent=False):
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM email_outbox WHERE id=?',(message_id,)).fetchone()
            if not row: raise DomainError(404,'Không tìm thấy mail.')
            self.store.authorize(actor,row['project_id'],('owner','technical'))
            if not note.strip() or row['state'] not in ('failed','uncertain','spooled') or row['state']=='uncertain' and not confirmed_not_sent:
                raise DomainError(409,'Cần ghi đối soát; mail uncertain chỉ gửi lại khi xác nhận chưa gửi.')
            pin=row['ledger_key'] if row['state']=='uncertain' and row['delivery_mode']=='gmail_mcp' else row['pinned_ledger']
            db.execute("UPDATE email_outbox SET state='queued',pinned_ledger=?,attempts=0,next_attempt=NULL,lease_until=NULL,last_error='' WHERE id=?",(pin,message_id))
            self.store.audit(db,row['project_id'],row['job_id'],actor['id'],'mail_retry_authorized',
                             {'mail_id':message_id,'note':redact(note),'confirmed_not_sent':bool(confirmed_not_sent),'previous_state':row['state'],'previous_attempts':row['attempts']})
