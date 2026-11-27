"""Native, cancellable project commands with bounded and redacted evidence."""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from app.connectors import _terminate_tree,redact
from app.repository import _WindowsJob


class CommandRunner:
    MAX_LOG=8*1024*1024

    @staticmethod
    def safe_argv(argv):
        result=[]
        secret_next=False
        for value in argv:
            result.append('[redacted]' if secret_next else redact(value))
            secret_next=value.casefold() in ('--password','--passwd','--token','--api-key','--api_key','--access-token','--client-secret','--secret')
        return result

    @staticmethod
    def command(argv,cwd=None):
        requested=argv[0]
        if not Path(requested).is_absolute() and ('/' in requested or '\\' in requested):
            requested=str((Path(cwd or Path.cwd())/requested).resolve())
        executable=shutil.which(requested)
        if not executable:
            raise RuntimeError('Không tìm thấy chương trình chạy test: '+argv[0])
        path=Path(executable)
        if os.name=='nt' and path.suffix.lower() in {'.cmd','.bat','.ps1'}:
            if path.stem.casefold() in ('npm','npx'):
                cli=path.parent/'node_modules/npm/bin'/('npm-cli.js' if path.stem.casefold()=='npm' else 'npx-cli.js')
                node=shutil.which('node')
                if node and cli.is_file():
                    return [node,str(cli),*argv[1:]]
            raise RuntimeError('Lệnh dạng shell cần PM cấu hình argv của chương trình native: '+argv[0])
        return [str(path),*argv[1:]]

    def run(self,argv,cwd,log_path,timeout,cancel_event=None,before_command=None,environment=None):
        start=time.monotonic()
        status,code,output='blocked',None,''
        cwd=Path(cwd).resolve(strict=True)
        log_path=Path(log_path)
        if cancel_event is not None and cancel_event.is_set():
            status,output='cancelled','Đã hủy trước khi bắt đầu lệnh.'
        else:
            if before_command:
                before_command()
            try:
                command=self.command(argv,cwd=cwd)
                from app.process_environment import child_environment
                env={**child_environment(), 'CI':'true','GIT_TERMINAL_PROMPT':'0','PYTHONUTF8':'1',
                     'PYTHONDONTWRITEBYTECODE':'1','PLAYWRIGHT_HTML_OPEN':'never','PW_TEST_HTML_REPORT_OPEN':'never',**(environment or {})}
                for key in ('GH_TOKEN','GITHUB_TOKEN','OPENAI_API_KEY','CODEX_API_KEY'):
                    env.pop(key,None)
                group={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW|0x4} if os.name=='nt' else {'start_new_session':True}
                owner=_WindowsJob() if os.name=='nt' else None
                child=None
                with tempfile.TemporaryFile() as stream:
                    try:
                        child=subprocess.Popen(command,cwd=cwd,shell=False,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,env=env,**group)
                        if owner:
                            owner.attach_and_resume(child)
                    except Exception:
                        if child is not None and child.poll() is None:
                            _terminate_tree(child)
                        if owner:
                            owner.close()
                        raise
                    status='failed'
                    while child.poll() is None:
                        if cancel_event is not None and cancel_event.is_set():
                            status='cancelled'
                            break
                        if time.monotonic()-start>=timeout:
                            status='timeout'
                            break
                        if os.fstat(stream.fileno()).st_size>self.MAX_LOG:
                            output='Log vượt giới hạn hỗ trợ.\n'
                            status='blocked'
                            break
                        time.sleep(.05)
                    if child.poll() is None:
                        if owner:
                            owner.close()
                        _terminate_tree(child)
                    elif status not in ('cancelled','timeout','blocked'):
                        code=child.returncode
                        status='passed' if code==0 else 'failed'
                    if owner:
                        owner.close()
                    stream.seek(0)
                    output+=stream.read(self.MAX_LOG).decode('utf-8',errors='replace')
            except (OSError,RuntimeError,ValueError) as error:
                status,output='blocked',str(error)
        output=redact(output)
        log_path.parent.mkdir(parents=True,exist_ok=True)
        log_path.write_text(output,encoding='utf-8')
        return {'argv':self.safe_argv(argv),'status':status,'exit_code':code,'duration_seconds':round(time.monotonic()-start,3),
                'tail':output[-12000:],'log_path':str(log_path)}
