"""Project-owned execution settings, separate from untrusted backlog content."""

import re
from pathlib import PurePosixPath


DEFAULT_AUTOMATION = {
    'enabled':True,'base_branch':'','workdir':'.',
    'allowed_paths':['tests/**','test/**','e2e/**','automation/**','src/test/**'],
    'setup_commands':[],'test_commands':[],'timeout_seconds':600,'max_fix_rounds':2,
    'monitor_reviews':True,'reviewers':[],
}


def relative_path(value, glob=False):
    if not isinstance(value,str) or not value or len(value)>250 or '\\' in value or ':' in value or '\x00' in value:
        return False
    path=PurePosixPath(value)
    return not path.is_absolute() and '..' not in path.parts and '.git' not in path.parts and not value.startswith('-') and not any(ord(ch)<32 for ch in value)


def automation_policy(value=None):
    if value is None:
        value={}
    if not isinstance(value,dict) or set(value)-set(DEFAULT_AUTOMATION):
        raise ValueError('Cấu hình A01 không hợp lệ.')
    result={key:value.get(key,default) for key,default in DEFAULT_AUTOMATION.items()}
    if type(result['enabled']) is not bool:
        raise ValueError('Quyền thực thi A01 phải là bật hoặc tắt.')
    if type(result['monitor_reviews']) is not bool:
        raise ValueError('Theo dõi PR review phải là bật hoặc tắt.')
    reviewers=result['reviewers']
    if not isinstance(reviewers,list) or len(reviewers)>30 or not all(isinstance(name,str) and re.fullmatch(r'(?=.{1,39}$)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*',name.strip()) for name in reviewers):
        raise ValueError('Reviewer cần là danh sách tối đa 30 GitHub username hợp lệ.')
    result['reviewers']=sorted({name.strip().casefold() for name in reviewers})
    branch=result['base_branch']
    if not isinstance(branch,str) or branch and (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,149}',branch) or '..' in branch or branch.endswith(('/','.lock','/HEAD'))):
        raise ValueError('Nhánh gốc không hợp lệ.')
    if not relative_path(result['workdir']):
        raise ValueError('Thư mục chạy test phải nằm trong repo.')
    patterns=result['allowed_paths']
    if not isinstance(patterns,list) or not 1<=len(patterns)<=30 or not all(relative_path(path,glob=True) for path in patterns):
        raise ValueError('Phạm vi sửa script phải là danh sách đường dẫn tương đối trong repo.')
    for key in ('setup_commands','test_commands'):
        commands=result[key]
        if not isinstance(commands,list) or len(commands)>15:
            raise ValueError('Lệnh setup/test phải là danh sách argv.')
        for command in commands:
            if not isinstance(command,list) or not 1<=len(command)<=40 or not all(isinstance(arg,str) and arg and len(arg)<=4000 and not any(ord(ch)<32 for ch in arg) for arg in command):
                raise ValueError('Mỗi lệnh cần một mảng argv, ví dụ ["npm", "test"].')
    if type(result['timeout_seconds']) is not int or not 1<=result['timeout_seconds']<=3600:
        raise ValueError('Timeout test phải từ 1 đến 3600 giây.')
    if type(result['max_fix_rounds']) is not int or not 0<=result['max_fix_rounds']<=3:
        raise ValueError('A01 được sửa test tối đa từ 0 đến 3 vòng.')
    return result
