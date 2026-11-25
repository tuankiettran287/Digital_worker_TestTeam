"""PM-owned scope for the employee's GitHub Actions inbox."""


def actions_policy(value=None):
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value)-{'enabled','workflow_ids'}:
        raise ValueError('Cấu hình theo dõi GitHub Actions không hợp lệ.')
    enabled = value.get('enabled', True)
    workflows = value.get('workflow_ids', [])
    if type(enabled) is not bool or not isinstance(workflows, list) or len(workflows)>50:
        raise ValueError('Theo dõi Actions cần trạng thái bật/tắt và tối đa 50 workflow ID.')
    if any(type(item) is not int or not 1<=item<=9_223_372_036_854_775_807 for item in workflows):
        raise ValueError('Workflow ID phải là số nguyên dương.')
    return {'enabled':enabled, 'workflow_ids':sorted(set(workflows))}
