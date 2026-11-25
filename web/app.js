'use strict';

const byId = (id) => document.getElementById(id);
const statuses = {
  queued: 'Đang chờ', running: 'Đang xử lý', awaiting_review: 'Chờ duyệt',
  needs_input: 'Cần bổ sung', approved: 'Đã duyệt', completed: 'Đã hoàn tất',
  rejected: 'Đã từ chối', exception: 'Có lỗi', cancelled: 'Đã hủy',
  superseded: 'Có bản nguồn mới',
  awaiting_delivery: 'Đang cập nhật và bàn giao',
};
const workerStates = {draft: 'Chưa kích hoạt', active: 'Đang hoạt động', paused: 'Tạm dừng'};
const employeeStates = {onboarding: 'Chờ bổ nhiệm', available: 'Sẵn sàng', working: 'Đang làm việc', waiting: 'Đang chờ phản hồi'};
const sources = {github: 'GitHub Issue', github_actions: 'GitHub Actions', sample: 'Đầu vào mẫu',
  manual: 'Thủ công', schedule: 'Theo lịch', handoff: 'Nhận bàn giao'};
const decisions = {approve: 'Duyệt', revise: 'Yêu cầu sửa', reject: 'Từ chối'};
const artifactDecisions = {...decisions, delegated: 'Đã bàn giao tự động'};
const teamWorkers = ['DW-T01', 'DW-L01', 'DW-A01', 'DW-A02', 'DW-T02', 'DW-M01'];
const handoffWorkers = teamWorkers.filter((id) => id !== 'DW-T02');
const routeKinds = {auto: 'Theo kết quả chuyên môn', dw: 'Nhân viên số', github: 'Người dùng GitHub', person: 'Đồng nghiệp nội bộ'};
const defaultRoutes = {
  'DW-T01': 'DW-L01 review test case',
  'DW-L01': 'Test được chấp thuận → DW-A01; cần sửa → DW-T01; kết quả khác → người duyệt',
  'DW-A01': 'PR và kết quả kiểm tra → người duyệt automation; test còn lỗi → DW-A02',
  'DW-A02': 'Bug sản phẩm → DW-T02; lỗi script / flaky → DW-A01; chưa rõ → người duyệt',
  'DW-T02': 'Theo cấu hình bàn giao bug bên dưới, mặc định DW-L01',
  'DW-M01': 'DW-L01 tiếp nhận kế hoạch, coverage và risk',
};
const handoffStates = {received: 'Chờ tiếp nhận', working: 'Đang xử lý', completed: 'Đã hoàn tất', cancelled: 'Đã hủy', delivered: 'Đã giao trên GitHub', returned: 'Đã chuyển lại cho DW'};
const teamOutcomes = {ready: 'Sẵn sàng bàn giao', approve: 'Chấp thuận', revise: 'Cần sửa', reject: 'Từ chối', product_bug: 'Bug sản phẩm',
  automation_issue: 'Lỗi automation', flaky: 'Test thiếu ổn định', infrastructure: 'Lỗi hạ tầng', unknown: 'Chưa rõ nguyên nhân', requirements: 'Cần thiết kế hoặc bổ sung test'};
const automationDefaults = {
  enabled: true, base_branch: '', workdir: '.',
  allowed_paths: ['tests/**', 'test/**', 'e2e/**', 'automation/**', 'src/test/**'],
  setup_commands: [], test_commands: [], timeout_seconds: 600, max_fix_rounds: 2,
  monitor_reviews: true, reviewers: [],
};
const automationPhases = {
  queued: 'Chờ triển khai', checkout: 'Chuẩn bị repo', reading: 'Đọc code dự án', coding: 'Viết automation',
  testing: 'Chạy kiểm tra', repairing: 'Sửa theo kết quả kiểm tra', committing: 'Lưu thay đổi', pushing: 'Đẩy nhánh',
  opening_pr: 'Mở PR', published: 'Đã mở PR', blocked: 'Cần bổ sung để tiếp tục',
  requires_attention: 'Cần đối soát', unchanged: 'Không có thay đổi',
};
const checkStates = {passed: 'Đạt', failed: 'Không đạt', timeout: 'Hết thời gian', cancelled: 'Đã hủy', blocked: 'Chưa xác nhận'};
const reviewWatchStates = {
  waiting: 'Chờ review GitHub', changes_requested: 'Có yêu cầu sửa', queued: 'Đã xếp lượt sửa',
  processing: 'Đang sửa theo review', updated: 'Đã cập nhật PR', approved: 'Có review chấp thuận',
  merged: 'PR đã merge', closed: 'PR đã đóng', needs_attention: 'Cần đối soát', paused: 'Tạm dừng theo dõi',
};
const actionsWatchStates = {
  waiting: 'Chờ kiểm tra', watching: 'Đang theo dõi', paused: 'Tạm dừng', needs_attention: 'Cần đối soát',
  unavailable: 'Chưa khả dụng',
};
const actionsPhases = {observed: 'Đã ghi nhận', pending: 'Chờ thu thập bằng chứng', queued: 'Đã giao DW-A02'};
const actionsStates = {
  completed: 'Đã kết thúc', in_progress: 'Đang chạy', pending: 'Đang chờ', queued: 'Đã xếp hàng',
  requested: 'Đã yêu cầu', waiting: 'Đang chờ', success: 'Đạt', failure: 'Thất bại', timed_out: 'Hết thời gian',
  action_required: 'Cần can thiệp', startup_failure: 'Lỗi khởi động', cancelled: 'Đã hủy', skipped: 'Đã bỏ qua',
  neutral: 'Trung lập', stale: 'Đã cũ',
};
const actionsFailures = new Set(['failure', 'timed_out', 'action_required', 'startup_failure']);
const githubReviewStates = {
  CHANGES_REQUESTED: 'Yêu cầu thay đổi', APPROVED: 'Chấp thuận', COMMENTED: 'Nhận xét',
  DISMISSED: 'Đã thu hồi', PENDING: 'Chưa gửi',
};
const auditLabels = {
  work_received: 'Đã tiếp nhận', work_started: 'Bắt đầu xử lý', work_retried: 'Đã đưa lại vào hàng đợi',
  work_exception: 'Lỗi xử lý', work_recovered: 'Đã khôi phục sau gián đoạn', review_escalated: 'Đã chuyển cấp duyệt',
  draft_created: 'Đã lưu bản nháp', review_approve: 'Đã duyệt', review_revise: 'Đã yêu cầu sửa',
  review_reject: 'Đã từ chối', handoff_completed: 'Đã xác nhận bàn giao',
  day_plan_recorded: 'Đã ghi kế hoạch ngày', worker_commissioned: 'Đã bổ nhiệm',
  worker_active: 'Đã tiếp tục bổ nhiệm', worker_paused: 'Đã tạm dừng bổ nhiệm',
  team_handoff_completed: 'Đã bàn giao phần việc tiếp theo', handoff_received: 'Đã gửi vào hộp việc đồng nghiệp',
  handoff_accepted: 'Đồng nghiệp đã tiếp nhận', handoff_finished: 'Đồng nghiệp đã hoàn tất',
  handoff_revision_requested: 'Người nhận đã yêu cầu sửa script',
  team_cycle_escalated: 'Đã chuyển người duyệt để xử lý chuỗi bàn giao',
};
const appointments = [
  ['business_owner', 'Chủ sở hữu nghiệp vụ', 'owner'],
  ['work_assigner', 'Người giao việc', 'assigner'],
  ['validator', 'Người duyệt chính', 'validator'],
  ['backup_validator', 'Người duyệt dự phòng', 'validator'],
  ['technical_owner', 'Phụ trách kỹ thuật', 'technical'],
];
const dateFormat = new Intl.DateTimeFormat('vi-VN', {dateStyle: 'short', timeStyle: 'short'});
const numberFormat = new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 1});
const state = {user: null, users: [], projects: [], employees: [], page: 'team', project: null, workers: [], jobs: [],
  request: 0, detailRequest: 0, teamRequest: 0, employeeRequest: 0, inboxRequest: 0, handoffRequest: 0,
  inbox: null, handoffs: null, metrics: null, actions: null, actionsReadFailed: false};
let saveEditor;
let polling = false;

function sameData(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

function readingDialog() {
  return Boolean(document.querySelector('dialog[open]'));
}

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value != null) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function button(label, handler, className = 'button') {
  const element = node('button', label, className);
  element.type = 'button';
  element.addEventListener('click', (event) => run(() => handler(event)));
  return element;
}

function option(value, label) {
  const element = node('option', label);
  element.value = value;
  return element;
}

function fillSelect(select, items, placeholder, value = select.value) {
  select.replaceChildren(option('', placeholder), ...items.map(([key, label]) => option(key, label)));
  select.value = items.some(([key]) => String(key) === String(value)) ? value : '';
}

function badge(key, labels) {
  const element = node('span', labels[key] ?? key ?? '—', 'badge');
  element.dataset.state = key ?? '';
  return element;
}

function date(value) {
  if (!value) return '—';
  const time = new Date(value);
  return Number.isNaN(time.valueOf()) ? value : dateFormat.format(time);
}

function readable(value) {
  return value && typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value ?? '');
}

function personName(id) {
  return state.users.find((user) => String(user.id) === String(id))?.name ?? id ?? '—';
}

function userHas(user, role, project = state.project?.id) {
  return user?.roles.includes(role) && (
    user.projects.includes('*') || user.projects.some((id) => String(id) === String(project))
  );
}

function can(...roles) {
  return roles.some((role) => userHas(state.user, role));
}

function projectPath(path = '', project = state.project) {
  return '/api/projects/' + encodeURIComponent(project.id) + path;
}

function jobPath(id, path = '') {
  return '/api/jobs/' + encodeURIComponent(id) + path;
}

function employeePath(id, path = '') {
  return '/api/employees/' + encodeURIComponent(id) + path;
}

async function api(path, method = 'GET', body) {
  const response = await fetch(path, {
    method,
    cache: 'no-store',
    headers: body === undefined ? {} : {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.text().then((raw) => JSON.parse(raw, readApiInteger)).catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== '/api/login') showLogin();
    const error = new Error(typeof data?.detail === 'string' ? data.detail : 'Yêu cầu thất bại (' + response.status + ').');
    error.status = response.status;
    throw error;
  }
  return data;
}

function readApiInteger(_key, value, context) {
  // Preserve exact GitHub identifiers when an API integer exceeds Number precision.
  if (Number.isInteger(value) && !Number.isSafeInteger(value) && /^[1-9]\d*$/.test(context?.source ?? '')) {
    return context.source;
  }
  return value;
}

function notify(message = '', error = false) {
  const notice = byId('notice');
  notice.hidden = !message;
  notice.textContent = message;
  notice.classList.toggle('form-error', error);
}

async function run(action) {
  try {
    await action();
  } catch (error) {
    notify(error.message, true);
  }
}

async function whileBusy(control, action) {
  control.disabled = true;
  try {
    return await action();
  } finally {
    control.disabled = false;
  }
}

function showLogin() {
  state.request++;
  state.detailRequest++;
  state.teamRequest++;
  state.employeeRequest++;
  state.inboxRequest++;
  state.handoffRequest++;
  Object.assign(state, {user: null, users: [], project: null, projects: [], employees: [], workers: [], jobs: [],
    inbox: null, handoffs: null, metrics: null, actions: null, actionsReadFailed: false});
  byId('editor').close();
  byId('job-dialog').close();
  byId('employee-dialog').close();
  byId('employee-grid').replaceChildren();
  renderInbox();
  renderHandoffs();
  byId('project-content').hidden = true;
  byId('empty-project').hidden = true;
  byId('workspace').hidden = true;
  byId('session').hidden = true;
  byId('login').hidden = false;
  byId('token').focus();
}

async function openWorkspace() {
  await loadViewer();
  byId('login').hidden = true;
  byId('workspace').hidden = false;
  byId('session').hidden = false;
  byId('session-name').textContent = state.user.name;
  await Promise.all([navigate('team'), loadInbox(), loadHandoffs()]);
}

async function navigate(page, preferredProject) {
  state.page = page;
  for (const tab of ['team', 'projects', 'handoffs', 'inbox']) {
    byId(tab + '-page').hidden = tab !== page;
    if (tab === page) byId(tab + '-tab').setAttribute('aria-current', 'page');
    else byId(tab + '-tab').removeAttribute('aria-current');
  }
  if (page === 'team') {
    await loadEmployees();
    return;
  }
  if (page === 'inbox') {
    renderInbox();
    await loadInbox();
    return;
  }
  if (page === 'handoffs') {
    renderHandoffs();
    await loadHandoffs();
    return;
  }
  byId('health').textContent = 'Đang kiểm tra kết nối…';
  void run(async () => {
    const health = await api('/api/health');
    byId('health').textContent = (health.codex_available ? 'Có Codex CLI' : 'Thiếu Codex CLI') +
      ' · ' + (health.github_available ? 'Có GitHub CLI' : 'Thiếu GitHub CLI');
  });
  await loadProjects(preferredProject);
}

async function loadEmployees(quiet = false) {
  const request = ++state.teamRequest;
  const section = byId('team-page');
  if (!quiet) section.setAttribute('aria-busy', 'true');
  if (!state.employees.length) byId('team-summary').textContent = 'Đang tải hồ sơ nhân viên số…';
  try {
    const employees = await api('/api/employees');
    if (request !== state.teamRequest || (quiet && (state.page !== 'team' || readingDialog() || sameData(employees, state.employees)))) return;
    state.employees = employees;
    const assigned = employees.filter((employee) => employee.assignments?.length).length;
    byId('team-summary').textContent = employees.length
      ? employees.length + ' nhân viên số · ' + assigned + ' người đã được bổ nhiệm vào dự án'
      : 'Chưa có hồ sơ nhân viên số.';
    byId('employee-grid').replaceChildren(...employees.map(employeeCard));
  } catch (error) {
    if (request === state.teamRequest && !state.employees.length) {
      byId('team-summary').textContent = 'Không tải được hồ sơ nhân viên số.';
    }
    throw error;
  } finally {
    if (request === state.teamRequest) section.removeAttribute('aria-busy');
  }
}

function employeeMetrics(metrics, expanded = false) {
  const list = node('dl', null, 'employee-metrics');
  const labels = [['open', 'Đang mở'], ['waiting', 'Đang chờ'], ['completed', 'Hoàn tất']];
  if (expanded) {
    labels.splice(1, 0, ['working', 'Đang làm']);
    labels.push(['review_minutes', 'Phút duyệt']);
  }
  for (const [key, label] of labels) {
    const item = node('div');
    const value = metrics?.[key];
    item.append(node('dt', label), node('dd', value == null ? '—' : numberFormat.format(value)));
    list.append(item);
  }
  return list;
}

function employeeCard(employee) {
  const card = node('article', null, 'panel employee-card');
  const header = node('div', null, 'employee-card-top');
  header.append(node('span', employee.id, 'worker-id'), badge(employee.state, employeeStates));
  const name = node('h2');
  name.append(button(employee.name, () => openEmployee(employee.id), 'text-button employee-name'));
  const commitments = employee.commitments ?? [];
  const current = commitments.find((item) => item.status === 'running') ?? commitments[0];
  const assignmentNames = employee.assignments?.map((assignment) => assignment.project_name) ?? [];
  const context = node('div', null, 'employee-context');
  context.append(node('p', 'Dự án', 'context-label'),
    node('p', assignmentNames.length ? assignmentNames.join(', ') : 'Chưa có bổ nhiệm', 'muted'));
  context.append(node('p', 'Cam kết hiện tại', 'context-label'));
  if (current) {
    context.append(button(current.title, () => openJob(current.job_id), 'text-button'),
      node('p', current.project_name + (current.due_at ? ' · Hạn ' + date(current.due_at) : ''), 'muted'));
  } else {
    context.append(node('p', 'Chưa có công việc đang mở', 'muted'));
  }
  card.append(header, name);
  if (employee.job_title !== employee.name) card.append(node('p', employee.job_title, 'employee-job-title'));
  card.append(node('p', employee.mission, 'employee-mission'), employeeMetrics(employee.metrics), context);
  return card;
}

function profileSection(title, content) {
  const section = node('section', null, 'profile-section');
  section.append(node('h3', title), content);
  return section;
}

function profileList(entries, empty, render) {
  if (!entries?.length) return node('p', empty, 'muted');
  const list = node('ul', null, 'profile-list');
  list.append(...entries.map((entry) => {
    const item = node('li');
    item.append(...render(entry));
    return item;
  }));
  return list;
}

function commitmentList(entries) {
  return profileList(entries, 'Chưa có cam kết công việc.', (item) => [
    button(item.title, () => openJob(item.job_id), 'text-button'),
    badge(item.status, statuses),
    node('p', item.project_name + (item.due_at ? ' · Hạn ' + date(item.due_at) : ''), 'muted'),
  ]);
}

function planSection(plan) {
  const section = node('div', null, 'profile-plan');
  if (!plan) {
    section.append(node('p', 'Chưa có kế hoạch được lưu.', 'muted'));
    return section;
  }
  section.append(node('p', 'Ngày ' + plan.day.split('-').reverse().join('/'), 'context-label'),
    node('p', plan.summary, 'plan-summary'),
    commitmentList(plan.commitments));
  return section;
}

function assignmentList(assignments) {
  return profileList(assignments, 'Chưa được bổ nhiệm vào dự án.', (assignment) => {
    const managers = node('dl', null, 'worker-meta');
    for (const [key, label] of appointments) {
      if (!assignment[key]) continue;
      managers.append(node('dt', label), node('dd', personName(assignment[key])));
    }
    const project = button(assignment.project_name, async () => {
      byId('employee-dialog').close();
      await navigate('projects', assignment.project_id);
    }, 'text-button');
    return [project, badge(assignment.state, workerStates), managers];
  });
}

function renderEmployee(employee, plan = employee.latest_plan) {
  byId('employee-title').textContent = employee.name;
  const body = byId('employee-detail');
  const summary = node('div', null, 'job-overview');
  summary.append(node('span', employee.id, 'worker-id'), node('span', employee.job_title),
    badge(employee.state, employeeStates));
  const actions = node('div', null, 'actions');
  if (employee.can_edit_profile) {
    actions.append(button('Sửa hồ sơ', () => editEmployee(employee)));
  }
  const canPlan = employee.assignments?.some((assignment) =>
    ['owner', 'assigner'].some((role) => userHas(state.user, role, assignment.project_id)));
  const planView = planSection(plan);
  if (canPlan) {
    actions.append(button('Lập kế hoạch hôm nay', (event) => whileBusy(event.currentTarget, async () => {
      const failure = node('p', null, 'form-error');
      try {
        const saved = await api(employeePath(employee.id, '/plan'), 'POST');
        planView.replaceChildren(...planSection(saved).childNodes);
      } catch (error) {
        failure.textContent = error.message;
        planView.replaceChildren(failure);
      }
    }), 'button primary'));
  }
  const knowledge = profileList(employee.approved_knowledge, 'Chưa có kết quả đã được duyệt.', (entry) => [
    node('strong', entry.project_name), node('p', entry.summary), node('p', date(entry.created_at), 'muted'),
  ]);
  const feedback = profileList(employee.recent_feedback, 'Chưa có phản hồi của người duyệt.', (entry) => [
    node('strong', decisions[entry.decision] ?? entry.decision),
    node('p', entry.project_name + ' · ' + date(entry.created_at), 'muted'), node('p', entry.reason),
  ]);
  const history = profileList(employee.history, 'Chưa có hoạt động.', (entry) => [
    node('strong', auditLabels[entry.action] ?? entry.action),
    node('p', [entry.project_name, date(entry.created_at)].filter(Boolean).join(' · '), 'muted'),
  ]);
  body.replaceChildren(summary, node('p', employee.mission), employeeMetrics(employee.metrics, true));
  if (actions.childElementCount) body.append(actions);
  if (employee.skill) {
    const capability = node('div');
    const skillLink = node('a', 'Tải SKILL.md', 'button');
    skillLink.href = employeePath(employee.id, '/skill');
    skillLink.setAttribute('download', employee.id + '-SKILL.md');
    capability.append(node('p', employee.skill.path, 'muted'), node('p', 'Phiên bản ' + employee.skill.sha256.slice(0, 12), 'muted'), skillLink);
    body.append(profileSection('Năng lực chuyên môn', capability));
  }
  body.append(profileSection('Kế hoạch công việc', planView),
    profileSection('Cam kết đang mở', commitmentList(employee.commitments)),
    profileSection('Bổ nhiệm và người phụ trách', assignmentList(employee.assignments)),
    profileSection('Phản hồi của người duyệt', feedback),
    profileSection('Kết quả đã được duyệt', knowledge),
    details('Lịch sử hoạt động', history));
}

async function openEmployee(id) {
  const dialog = byId('employee-dialog');
  const request = ++state.employeeRequest;
  byId('employee-title').textContent = 'Hồ sơ nhân viên số';
  byId('employee-detail').replaceChildren(node('p', 'Đang tải hồ sơ…', 'muted'));
  if (!dialog.open) dialog.showModal();
  try {
    const employee = await api(employeePath(id));
    if (request === state.employeeRequest && dialog.open) renderEmployee(employee);
  } catch (error) {
    if (request === state.employeeRequest && dialog.open) {
      byId('employee-detail').replaceChildren(node('p', error.message, 'form-error'));
    }
  }
}

function editEmployee(employee) {
  openEditor('Sửa hồ sơ ' + employee.id, [
    field('Tên hiển thị', 'name', {value: employee.name, required: true, maxLength: 150}),
    field('Trách nhiệm', 'mission', {value: employee.mission, multiline: true, rows: 5, required: true, maxLength: 5000}),
  ], 'Lưu hồ sơ', async (data) => {
    const name = data.get('name').trim();
    const mission = data.get('mission').trim();
    if (!name || !mission) throw new Error('Nhập tên và trách nhiệm của nhân viên số.');
    await api(employeePath(employee.id), 'PATCH', {name, mission});
    await Promise.all([loadEmployees(), openEmployee(employee.id)]);
    notify('Đã lưu hồ sơ nhân viên số.');
  });
}

async function loadViewer() {
  const {user, users} = await api('/api/me');
  Object.assign(state, {user, users});
}

function renderInbox() {
  const {items = [], unread = 0} = state.inbox ?? {};
  const count = byId('inbox-count');
  count.hidden = unread === 0;
  count.textContent = unread;
  byId('inbox-list').replaceChildren(...items.map((item) => {
    const row = node('li', null, 'panel inbox-item');
    const title = node('div', null, 'inbox-item-title');
    const open = button(item.title, (event) => whileBusy(event.currentTarget, async () => {
      if (!item.read) {
        await api('/api/notifications/' + encodeURIComponent(item.id) + '/read', 'POST');
        await loadInbox();
      }
      if (item.job_id) await openJob(item.job_id);
      else await navigate('projects', item.project_id);
    }), 'text-button');
    title.append(open);
    if (!item.read) title.append(node('span', 'Chưa đọc', 'inbox-unread'));
    row.append(title, node('p', item.message), node('p', [
      item.project_name, date(item.created_at),
    ].filter(Boolean).join(' · '), 'muted'));
    return row;
  }));
  byId('inbox-summary').textContent = !state.inbox ? 'Đang tải thông báo…' : items.length
    ? (unread ? unread + ' thông báo chưa đọc' : 'Đã đọc tất cả thông báo')
    : 'Chưa có thông báo.';
}

async function loadInbox(quiet = false) {
  const request = ++state.inboxRequest;
  const inbox = await api('/api/notifications');
  if (request !== state.inboxRequest || (quiet && readingDialog()) || sameData(inbox, state.inbox)) return;
  state.inbox = inbox;
  renderInbox();
}

function canActOnHandoff(item) {
  return item.target_kind === 'person' && state.user && (
    String(state.user.id) === String(item.target) ||
    ['owner', 'assigner'].some((role) => userHas(state.user, role, item.project_id))
  );
}

function handoffRecipient(item) {
  if (item.target_kind === 'github') return 'GitHub @' + item.target;
  return item.recipient_name || (item.target_kind === 'person' ? personName(item.target) : item.target) || 'Người duyệt';
}

function handoffProgress(item) {
  if (item.status === 'delivered') return 'Đã giao issue trên GitHub. Chưa có xác nhận tiếp nhận hoặc hoàn tất từ người nhận.';
  if (item.status === 'cancelled') return 'Bàn giao đã được hủy. Xem công việc nguồn để biết thay đổi cần xử lý.';
  if (item.status === 'returned') return 'Người nhận đã yêu cầu sửa script và chuyển lại cho DW-A01. Theo dõi kết quả cập nhật trong cùng công việc và PR.';
  if (item.status === 'completed') return 'Đã hoàn tất phần việc' + (item.completed_at ? ' · ' + date(item.completed_at) : '') + '.';
  if (item.status === 'working') return item.target_kind === 'dw'
    ? 'DW đã bắt đầu xử lý phần việc tiếp theo.'
    : 'Đã tiếp nhận' + (item.accepted_at ? ' · ' + date(item.accepted_at) : '') + '. Chờ xác nhận hoàn tất.';
  return item.target_kind === 'dw'
    ? 'Đã vào hàng đợi của DW. Nhân viên sẽ tự bắt đầu theo bổ nhiệm trong dự án.'
    : 'Chờ đồng nghiệp tiếp nhận phần việc.';
}

function handoffCard(item, compact = false) {
  const row = node('li', null, compact ? 'handoff-item' : 'panel handoff-item');
  const heading = node('div', null, 'handoff-heading');
  const route = node('p', null, 'handoff-route');
  route.append(node('span', item.from_worker_id, 'worker-id'), node('span', ' → ', 'muted'), node('strong', handoffRecipient(item)));
  heading.append(route, badge(item.status, handoffStates));
  const title = node(compact ? 'h4' : 'h2', item.title, 'handoff-title');
  row.append(heading, title, node('p', [item.project_name, date(item.created_at)].filter(Boolean).join(' · '), 'muted handoff-meta'));
  if (item.outcome) row.append(node('p', 'Kết quả chuyên môn: ' + (teamOutcomes[item.outcome] ?? item.outcome), 'handoff-outcome'));
  if (item.reason) row.append(node('p', item.reason));
  row.append(node('p', handoffProgress(item), 'muted handoff-progress'));
  const actions = node('div', null, 'actions handoff-actions');
  if (canActOnHandoff(item)) {
    if (item.status === 'received') actions.append(button('Tiếp nhận phần việc', (event) =>
      whileBusy(event.currentTarget, () => handoffMutation(item, '/accept', undefined, 'Đã tiếp nhận phần việc.')), 'button primary'));
    if (item.status === 'working') actions.append(button('Xác nhận hoàn tất', () => completeHandoff(item), 'button primary'));
    if (item.from_worker_id === 'DW-A01' && ['received', 'working'].includes(item.status)) {
      actions.append(button('Yêu cầu sửa script', () => reviseAutomationHandoff(item)));
    }
  }
  if (item.to_job_id) actions.append(button('Xem việc tiếp theo', () => openJob(item.to_job_id)));
  if (item.from_job_id) actions.append(button('Xem kết quả nguồn', () => openJob(item.from_job_id)));
  const source = sourceLink(item.source_url);
  if (source) {
    source.className = 'button';
    actions.append(source);
  }
  if (actions.childElementCount) row.append(actions);
  return row;
}

function renderHandoffs() {
  const {items = [], pending_count = 0} = state.handoffs ?? {};
  const count = byId('handoffs-count');
  count.hidden = pending_count === 0;
  count.textContent = pending_count;
  count.setAttribute('aria-label', pending_count + ' bàn giao đang mở');
  const projects = new Map(state.projects.map((project) => [String(project.id), project.name]));
  for (const item of items) projects.set(String(item.project_id), item.project_name || item.project_id);
  fillSelect(byId('handoff-project-filter'), [...projects], 'Tất cả dự án');
  const project = byId('handoff-project-filter').value;
  const view = byId('handoff-view-filter').value;
  const shown = items.filter((item) => (!project || String(item.project_id) === project) && (
    view === 'all' || (['received', 'working'].includes(item.status) && (view !== 'mine' || canActOnHandoff(item)))
  ));
  byId('handoffs-list').replaceChildren(...shown.map((item) => handoffCard(item)));
  byId('handoffs-summary').textContent = !state.handoffs ? 'Đang tải bàn giao…'
    : shown.length + ' bàn giao phù hợp · ' + pending_count + ' bàn giao đang mở trong phạm vi của bạn';
  const empty = byId('handoffs-empty');
  empty.hidden = !state.handoffs || shown.length > 0;
  empty.textContent = view === 'mine'
    ? 'Bạn chưa có phần việc cần tiếp nhận hoặc hoàn tất.'
    : items.length ? 'Không có bàn giao phù hợp bộ lọc.'
      : 'Chưa có bàn giao. Khi DW hoàn thành phần việc, đồng nghiệp tiếp theo sẽ tự nhận theo tuyến của dự án.';
}

async function loadHandoffs(quiet = false) {
  const request = ++state.handoffRequest;
  const viewer = state.user;
  try {
    const handoffs = await api('/api/handoffs');
    if (viewer !== state.user || request !== state.handoffRequest || (quiet && readingDialog()) || sameData(handoffs, state.handoffs)) return;
    state.handoffs = handoffs;
    renderHandoffs();
  } catch (error) {
    if (request === state.handoffRequest && !state.handoffs) byId('handoffs-summary').textContent = 'Không tải được bàn giao. Chọn Làm mới để thử lại.';
    throw error;
  }
}

async function handoffMutation(item, path, payload, message) {
  await api('/api/handoffs/' + encodeURIComponent(item.id) + path, 'POST', payload);
  await Promise.all([loadHandoffs(), loadInbox()]);
  if (byId('job-dialog').open && state.openJobId != null) await openJob(state.openJobId);
  notify(message);
}

function completeHandoff(item) {
  openEditor('Hoàn tất phần việc bàn giao', [
    node('p', item.title, 'result-summary'),
    field('Kết quả thực hiện và ghi chú bàn giao', 'note', {multiline: true, required: true, maxLength: 10000,
      hint: 'Ghi kết quả đã áp dụng hoặc nơi lưu bằng chứng để đồng nghiệp có thể theo dõi.'}),
  ], 'Xác nhận hoàn tất', (data) => {
    const note = data.get('note').trim();
    if (!note) throw new Error('Nhập kết quả và ghi chú trước khi hoàn tất.');
    return handoffMutation(item, '/complete', {note}, 'Đã xác nhận hoàn tất phần việc bàn giao.');
  });
}

function reviseAutomationHandoff(item) {
  openEditor('Yêu cầu DW-A01 sửa script', [
    node('p', item.title, 'result-summary'),
    node('p', 'DW-A01 sẽ sửa và chạy kiểm tra lại trên cùng nhánh và PR, rồi bàn giao kết quả mới để review. PR không được tự merge.', 'muted field-hint'),
    field('Nội dung cần sửa', 'note', {multiline: true, required: true, rows: 5, maxLength: 10000,
      hint: 'Ghi rõ script, hành vi hoặc kết quả kiểm tra cần thay đổi để DW-A01 có thể thực hiện.'}),
  ], 'Gửi yêu cầu sửa', (data) => {
    const note = String(data.get('note') ?? '').trim();
    if (!note) throw new Error('Nhập nội dung cần sửa trước khi gửi cho DW-A01.');
    return handoffMutation(item, '/revise', {note}, 'Đã chuyển yêu cầu sửa script cho DW-A01. Kết quả mới sẽ cập nhật cùng PR.');
  });
}

async function loadProjects(preferred = state.project?.id) {
  const viewer = state.user;
  const projects = await api('/api/projects');
  if (viewer !== state.user) return;
  state.projects = projects;
  const selected = projects.find((project) => String(project.id) === String(preferred)) ?? projects[0];
  const create = state.user.roles.includes('owner');
  byId('new-project').hidden = !create || !selected;
  byId('empty-create').hidden = !create;
  byId('switch-project').hidden = !selected;
  byId('empty-project').hidden = !!selected;
  byId('empty-text').textContent = create
    ? 'Tạo dự án để bổ nhiệm nhân viên số và giao công việc. Có thể thêm kho GitHub sau.'
    : 'Liên hệ chủ sở hữu để được cấp quyền vào dự án.';
  byId('project-content').hidden = !selected;
  if (!selected) return;
  byId('project-select').replaceChildren(...projects.map((project) => option(project.id, project.name)));
  byId('project-select').value = selected.id;
  await loadProject(selected);
}

async function loadProject(project = state.project, quiet = false) {
  if (!project) return;
  const request = ++state.request;
  const changed = String(state.project?.id) !== String(project.id);
  const actionsBindingChanged = changed || state.project?.repo !== project.repo;
  if (!quiet) state.project = project;
  if (!quiet && actionsBindingChanged) resetActionsMonitor();
  if (changed) {
    byId('job-dialog').close();
    byId('project-content').setAttribute('aria-busy', 'true');
    byId('worker-grid').replaceChildren();
    byId('queue-body').replaceChildren();
    byId('metrics').replaceChildren();
    byId('worker-summary').textContent = 'Đang tải bổ nhiệm…';
    byId('queue-summary').textContent = 'Đang tải công việc…';
    byId('empty-queue').hidden = true;
    state.workers = [];
    state.jobs = [];
    state.metrics = null;
  }
  if (!quiet) renderProject();
  try {
    const [workers, jobs, metrics, actions] = await Promise.all([
      api(projectPath('/workers', project)),
      api(projectPath('/jobs', project)),
      api(projectPath('/metrics', project)),
      api(projectPath('/actions', project))
        .then((feed) => feed?.watch && Array.isArray(feed.runs) ? feed : null)
        .catch(() => null),
    ]);
    if (request !== state.request || (quiet && (state.page !== 'projects' || readingDialog()))) return;
    const workersChanged = !sameData(state.workers, workers);
    const jobsChanged = !sameData(state.jobs, jobs);
    const metricsChanged = !sameData(state.metrics, metrics);
    if (quiet && actionsBindingChanged) resetActionsMonitor();
    const runsChanged = actions && !sameData(state.actions?.runs, actions.runs);
    if (actions) state.actions = actions;
    state.actionsReadFailed = !actions;
    Object.assign(state, {project, workers, jobs, metrics});
    if (runsChanged) renderActionsRuns(actions.runs, project.repo);
    if (!quiet || workersChanged) renderWorkers();
    else renderProject();
    if (!quiet || workersChanged || jobsChanged) renderQueue();
    if (!quiet || metricsChanged) renderMetrics(metrics);
  } finally {
    if (request === state.request) byId('project-content').removeAttribute('aria-busy');
  }
}

function renderProject() {
  const project = state.project;
  byId('project-name').textContent = project.name;
  byId('repository').textContent = project.repo ? 'Kho GitHub · ' + project.repo : 'Chưa kết nối kho GitHub';
  const active = state.workers.some((worker) => worker.state === 'active');
  let monitoring = 'Theo dõi tự động đang tắt';
  if (project.auto_sync) {
    if (!project.repo) monitoring = 'Chờ kết nối kho GitHub';
    else if (!active) monitoring = 'Chờ bổ nhiệm nhân viên số';
    else monitoring = 'Tự theo dõi và làm việc · Kiểm tra mỗi ' + (project.monitor_interval_seconds ?? 60) + ' giây';
  }
  byId('sync-state').textContent = monitoring +
    (project.last_sync ? ' · Kiểm tra gần nhất ' + date(project.last_sync) : ' · Chưa kiểm tra');
  byId('sync-error').hidden = !project.last_error;
  byId('sync-error').textContent = project.last_error ?? '';
  byId('team-autonomy-state').textContent = (project.team_autonomy ?? true)
    ? 'DW tự phối hợp theo kết quả chuyên môn và tuyến được giao trong dự án.'
    : 'Phối hợp tự động trong đội đang tắt. DW-T02 tiếp tục theo cấu hình bug riêng.';
  const routes = byId('team-route-summary');
  routes.replaceChildren(...teamWorkers.map((id) => {
    const item = node('div');
    item.append(node('dt', id), node('dd', routeDescription(id, project)));
    return item;
  }));
  const bugRoute = project.handoff_routes?.['DW-T02'];
  const destination = bugRoute && bugRoute.kind !== 'auto' ? routeDescription('DW-T02', project)
    : project.bug_handoff_kind === 'github' ? 'GitHub @' + project.bug_handoff_target : project.bug_handoff_target ?? 'DW-L01';
  byId('bug-handoff-state').textContent = (project.bug_autopublish ?? true)
    ? 'DW-T02 · Tự cập nhật bug đủ thông tin và bàn giao đến ' + destination
    : 'DW-T02 · Chuyển bản nháp bug đến người duyệt';
  const automation = {...automationDefaults, ...project.automation};
  byId('automation-state').textContent = !automation.enabled
    ? 'DW-A01 · Chỉ soạn bản nháp theo cấu hình dự án'
    : !project.repo ? 'DW-A01 · Chờ gán repo để triển khai, chạy kiểm tra và mở PR'
      : 'DW-A01 · Triển khai trên repo, chạy kiểm tra và mở PR · Tối đa ' + automation.max_fix_rounds + ' vòng sửa';
  byId('review-policy-state').textContent = automation.monitor_reviews
    ? 'PR review · Tự nhận yêu cầu thay đổi từ reviewer tin cậy' +
      (automation.reviewers.length ? ' · Bổ sung: ' + automation.reviewers.map((reviewer) => '@' + reviewer).join(', ') : '') + ' · Không tự merge'
    : 'PR review · Theo dõi yêu cầu thay đổi đang tắt';
  renderActionsMonitor(project);
  byId('edit-project').hidden = !can('owner');
  byId('sync').hidden = !can('owner', 'assigner') || !project.repo;
  byId('samples').hidden = !can('owner', 'assigner');
  byId('manual').hidden = !can('owner', 'assigner');
  byId('samples').disabled = !active;
  byId('manual').disabled = byId('samples').disabled;
}

function resetActionsMonitor() {
  state.actions = null;
  state.actionsReadFailed = false;
  byId('actions-recent').open = false;
  renderActionsRuns([]);
}

function renderActionsMonitor(project) {
  const watch = state.actions?.watch;
  const paused = project.actions?.enabled === false || !project.auto_sync || project.team_autonomy === false;
  const status = paused ? 'paused' : watch?.status ?? 'waiting';
  const badge = byId('actions-status');
  badge.dataset.state = status;
  badge.textContent = actionsWatchStates[status] ?? actionsWatchStates.waiting;
  const summary = [];
  if (!project.repo) summary.push('Chờ gán kho GitHub');
  if (project.actions?.workflow_ids?.length) {
    summary.push('Workflow ID ' + project.actions.workflow_ids.join(', '));
  } else if (project.repo) {
    summary.push('Tất cả workflow');
  }
  if (project.repo) {
    summary.push(watch?.last_checked ? 'Kiểm tra gần nhất ' + date(watch.last_checked) : 'Chưa kiểm tra');
  }
  if (watch?.pending_count > 0) summary.push(watch.pending_count + ' run chờ thu thập bằng chứng');
  byId('actions-watch-meta').textContent = summary.join(' · ');
  const error = byId('actions-watch-error');
  error.textContent = [
    state.actionsReadFailed ? 'Không tải được trạng thái GitHub Actions. Sẽ thử lại trong lần làm mới tiếp theo.' : '',
    watch?.last_error,
  ].filter(Boolean).join(' ');
  error.hidden = !error.textContent;
  byId('actions-empty').hidden = !project.repo || !state.actions || state.actions.runs.length > 0;
}

function renderActionsRuns(runs, repo) {
  const recent = byId('actions-recent');
  recent.hidden = !runs.length;
  const title = byId('actions-runs-title');
  title.textContent = 'Run gần đây (' + runs.length + ')';
  const items = runs.map((run) => {
    const item = node('li', null, 'actions-run-row');
    const info = node('div', null, 'actions-run-info');
    const heading = node('div', null, 'actions-heading');
    heading.append(node('strong', run.name || 'Workflow #' + run.workflow_id),
      badge(run.conclusion ?? run.status, actionsStates));
    const sha = typeof run.head_sha === 'string' ? run.head_sha.slice(0, 12) : '';
    info.append(heading, node('p', [
      'Run #' + run.id, 'Lần chạy ' + run.attempt, run.branch, sha,
      run.updated_at ? date(run.updated_at) : '',
    ].filter(Boolean).join(' · '), 'muted'));
    if (run.phase) info.append(node('p', actionsPhases[run.phase] ?? run.phase, 'muted'));
    if (run.error) info.append(node('p', run.error, 'form-error'));
    const links = node('div', null, 'actions actions-run-links');
    if (typeof run.repo === 'string' && run.repo.toLowerCase() === repo?.toLowerCase()) {
      const link = actionsLink(run.url, run, 'Mở run trên GitHub');
      if (link) links.append(link);
    }
    if (run.job_id) links.append(button('Xem việc DW-A02', () => openJob(run.job_id)));
    item.append(info);
    if (links.childElementCount) item.append(links);
    return item;
  });
  byId('actions-runs').replaceChildren(...items);
}

function routeDescription(id, project) {
  const route = project.handoff_routes?.[id] ?? {kind: 'auto', target: ''};
  if (route.kind === 'auto') {
    if (id === 'DW-T02') return 'Tự động · ' + (project.bug_handoff_kind === 'github'
      ? 'GitHub @' + project.bug_handoff_target : project.bug_handoff_target || 'DW-L01');
    if (id === 'DW-A01' && project.automation?.enabled === false) return 'Tự động · Bản nháp và kế hoạch xác minh → người duyệt automation';
    return 'Tự động · ' + defaultRoutes[id];
  }
  if (route.kind === 'github') return 'GitHub @' + route.target;
  if (route.kind === 'person') return 'Đồng nghiệp · ' + personName(route.target);
  return route.target;
}

function renderMetrics(metrics) {
  const rate = metrics.accepted_as_is_rate;
  const values = [
    ['Tổng công việc', metrics.total],
    ['Đang chờ', metrics.queued],
    ['Đang xử lý', metrics.running],
    ['Chờ duyệt', metrics.awaiting_review],
    ['Cần bổ sung', metrics.needs_input],
    ['Đã hoàn tất', metrics.completed],
    ['Quá hạn', metrics.overdue],
    ['Duyệt ngay', rate == null ? '—' : numberFormat.format(rate) + '%'],
    ['Phút duyệt', metrics.review_minutes],
  ];
  byId('metrics').replaceChildren(...values.map(([label, value]) => {
    const item = node('div', null, 'metric');
    item.append(node('span', label), node('strong', value ?? '—'));
    return item;
  }));
}

function renderWorkers() {
  const {workers} = state;
  const active = workers.filter((worker) => worker.state === 'active').length;
  byId('worker-summary').textContent = active + '/' + workers.length + ' nhân viên số đang hoạt động trong dự án';
  byId('worker-grid').replaceChildren(...workers.map(workerCard));
  fillSelect(byId('worker-filter'), workers.map((worker) => [worker.id, worker.employee_name ?? worker.id]), 'Tất cả nhân viên số');
  renderProject();
}

function workerCard(worker) {
  const card = node('article', null, 'panel worker-card');
  const heading = node('div', null, 'worker-top');
  heading.append(node('span', worker.id, 'worker-id'), badge(worker.state, workerStates));
  const name = node('h3');
  name.append(button(worker.employee_name ?? worker.name, () => openEmployee(worker.employee_id ?? worker.id), 'text-button'));
  card.append(heading, name, node('p', worker.description, 'worker-description'));
  const metadata = node('dl', null, 'worker-meta');
  metadata.append(
    node('dt', 'Nhãn định tuyến tùy chọn'), node('dd', worker.label, 'mono'),
    node('dt', 'Người duyệt'), node('dd', worker.validator ? personName(worker.validator) : worker.reviewer_role || '—'),
  );
  if (worker.state !== 'draft') metadata.append(node('dt', 'SLA'), node('dd', worker.sla_hours + ' giờ'));
  card.append(metadata);
  const actions = node('div', null, 'actions worker-actions');
  if (can('owner')) {
    actions.append(button(worker.state === 'draft' ? 'Bổ nhiệm và kích hoạt' : 'Sửa bổ nhiệm',
      () => editWorker(worker), worker.state === 'draft' ? 'button primary' : 'button'));
  }
  if (can('owner', 'technical') && ['active', 'paused'].includes(worker.state)) {
    const next = worker.state === 'active' ? 'paused' : 'active';
    actions.append(button(next === 'paused' ? 'Tạm dừng' : 'Tiếp tục', (event) => {
      if (next === 'paused') {
        const explanation = node('p', 'Tạm dừng bổ nhiệm sẽ dừng lượt xử lý đang chạy và giữ các công việc chờ trong hàng đợi.');
        openEditor('Tạm dừng ' + worker.id, [explanation], 'Tạm dừng', () => changeWorkerState(worker, next));
        return;
      }
      return whileBusy(event.currentTarget, () => changeWorkerState(worker, next));
    }));
  }
  if (actions.childElementCount) card.append(actions);
  return card;
}

async function changeWorkerState(worker, next) {
  await api(projectPath('/workers/' + encodeURIComponent(worker.id) + '/state'), 'POST', {state: next});
  await loadProject();
  notify(worker.id + (next === 'paused' ? ' đã được tạm dừng.' : ' đã tiếp tục hoạt động.'));
}

function renderQueue() {
  const worker = byId('worker-filter').value;
  const status = byId('status-filter').value;
  const jobs = state.jobs.filter((job) => (!worker || job.worker_id === worker) && (!status || job.status === status));
  byId('queue-summary').textContent = jobs.length + ' / ' + state.jobs.length + ' công việc';
  byId('queue-body').replaceChildren(...jobs.map((job) => {
    const row = node('tr');
    const title = node('th');
    title.scope = 'row';
    title.append(button(job.title, () => openJob(job.id), 'text-button'));
    const statusCell = node('td');
    statusCell.append(badge(job.status, statuses));
    const workerName = state.workers.find((entry) => entry.id === job.worker_id)?.employee_name ?? job.worker_id;
    row.append(title, node('td', workerName), statusCell,
      node('td', sources[job.source_kind] ?? job.source_kind), node('td', date(job.due_at)));
    return row;
  }));
  byId('queue-table').hidden = jobs.length === 0;
  byId('empty-queue').hidden = jobs.length > 0;
  byId('empty-queue').textContent = state.jobs.length
    ? 'Không có công việc phù hợp bộ lọc.'
    : 'Chưa có công việc. Khi đã kết nối kho GitHub và bổ nhiệm nhân viên số, DW sẽ tự tìm việc phù hợp với chức trách.';
}

function field(label, name, options = {}) {
  const wrapper = node('label', null, options.type === 'checkbox' ? 'check-field' : 'field');
  const input = node(options.choices ? 'select' : options.multiline ? 'textarea' : 'input');
  if (options.type) input.type = options.type;
  input.name = name;
  input.required = !!options.required;
  if (options.choices) fillSelect(input, options.choices, 'Chọn ' + label.toLowerCase(), options.value);
  else if (options.type === 'checkbox') input.checked = !!options.value;
  else input.value = options.value ?? '';
  if (options.min != null) input.min = options.min;
  if (options.max != null) input.max = options.max;
  if (options.step != null) input.step = options.step;
  if (options.maxLength != null) input.maxLength = options.maxLength;
  if (options.multiline) input.rows = options.rows ?? 4;
  wrapper.append(node('span', label), input);
  if (options.hint) wrapper.append(node('small', options.hint, 'muted field-hint'));
  return wrapper;
}

function openEditor(title, fields, submitLabel, save) {
  const dialog = byId('editor');
  byId('editor-title').textContent = title;
  byId('editor-fields').replaceChildren(...fields);
  byId('editor-error').hidden = true;
  byId('editor-submit').textContent = submitLabel;
  saveEditor = save;
  dialog.showModal();
}

function teamRouteFields(id, project) {
  const route = project?.handoff_routes?.[id] ?? {kind: 'auto', target: ''};
  const group = node('fieldset', null, 'route-editor');
  group.append(node('legend', id, 'worker-id'));
  const kind = field('Cách bàn giao', 'route_kind_' + id, {choices: Object.entries(routeKinds), value: route.kind, required: true});
  const dw = field('Nhân viên số nhận phần việc', 'route_dw_' + id, {
    choices: teamWorkers.filter((worker) => worker !== id).map((worker) => [worker, worker]),
    value: route.kind === 'dw' ? route.target : '', hint: 'DW nhận cần được bổ nhiệm và đang hoạt động trong dự án.',
  });
  const github = field('Tên người dùng GitHub', 'route_github_' + id, {
    value: route.kind === 'github' ? route.target : '', maxLength: 39,
    hint: 'Username có thể nhận issue trong kho của dự án.',
  });
  const users = state.users.filter((user) => user.projects.includes('*') ||
    (project && user.projects.some((projectId) => String(projectId) === String(project.id))));
  const person = field('Đồng nghiệp nhận phần việc', 'route_person_' + id, {
    choices: users.map((user) => [user.id, user.name]), value: route.kind === 'person' ? route.target : '',
    hint: users.length ? 'Chọn tài khoản có quyền trong dự án.' : 'Chưa có tài khoản trong phạm vi dự án. Cấp quyền rồi quay lại cấu hình tuyến.',
  });
  const automatic = node('p', defaultRoutes[id], 'muted field-hint');
  function updateRoute() {
    const selected = kind.querySelector('select').value;
    automatic.hidden = selected !== 'auto';
    for (const [wrapper, expected] of [[dw, 'dw'], [github, 'github'], [person, 'person']]) {
      wrapper.hidden = selected !== expected;
      wrapper.querySelector('input, select').required = !wrapper.hidden;
    }
  }
  kind.querySelector('select').addEventListener('change', updateRoute);
  group.append(kind, automatic, dw, github, person);
  updateRoute();
  return group;
}

function automationFields(project) {
  const config = {...automationDefaults, ...project?.automation};
  const setup = field('Lệnh chuẩn bị môi trường (JSON)', 'automation_setup_commands', {
    multiline: true, rows: 3, value: JSON.stringify(config.setup_commands, null, 2),
    hint: 'Mảng các lệnh argv, ví dụ [["npm", "ci"]]. Để trống dùng nhận diện Playwright/Pytest. Không dùng chuỗi shell.',
  });
  const tests = field('Lệnh kiểm tra (JSON)', 'automation_test_commands', {
    multiline: true, rows: 3, value: JSON.stringify(config.test_commands, null, 2),
    hint: 'Mỗi lệnh là một mảng tên chương trình và tham số, ví dụ [["python", "-m", "pytest", "tests"]]. Để trống dùng nhận diện Playwright/Pytest.',
  });
  setup.classList.add('command-field');
  tests.classList.add('command-field');
  const section = details('DW-A01 triển khai và kiểm tra repo',
    field('Cho phép DW-A01 triển khai và mở PR', 'automation_enabled', {type: 'checkbox', value: config.enabled,
      hint: 'Dùng repo được gán và checkout riêng cho mỗi việc. Tắt tùy chọn này để chỉ soạn bản nháp. Đầu vào mẫu luôn giữ chế độ bản nháp.'}),
    node('p', 'PR sẵn sàng review khi kiểm tra đạt. Nếu vẫn lỗi sau số vòng sửa cho phép, DW-A01 mở draft PR và bàn giao kết quả thật cho DW-A02. DW không merge PR.', 'muted field-hint'),
    field('Tự theo dõi và sửa theo GitHub PR review', 'automation_monitor_reviews', {
      type: 'checkbox', value: config.monitor_reviews,
      hint: 'Service nền đọc review theo chu kỳ của dự án, cập nhật cùng công việc, nhánh và PR. Chỉ review yêu cầu thay đổi từ người được tin cậy mới tạo lượt sửa; bình luận issue không tạo lượt sửa.',
    }),
    field('GitHub reviewer tin cậy bổ sung', 'automation_reviewers', {
      multiline: true, rows: 3, value: config.reviewers.join('\n'), maxLength: 4000,
      hint: 'Mỗi dòng một username GitHub. Mặc định tin cậy tài khoản User có quan hệ OWNER, MEMBER hoặc COLLABORATOR trong repo. Username thêm ở đây được cấp quyền yêu cầu DW-A01 tự sửa; không thêm tài khoản bot.',
    }),
    field('Nhánh gốc', 'automation_base_branch', {value: config.base_branch,
      hint: 'Để trống để dùng nhánh mặc định của repo.'}),
    field('Thư mục chạy lệnh trong repo', 'automation_workdir', {value: config.workdir, required: true,
      hint: 'Đường dẫn tương đối, dùng . cho thư mục gốc của repo.'}),
    field('Phạm vi file được sửa', 'automation_allowed_paths', {multiline: true, rows: 5,
      value: config.allowed_paths.join('\n'), required: true,
      hint: 'Mỗi dòng một mẫu đường dẫn tính từ gốc repo, ví dụ tests/**. Chỉ đặt phạm vi automation được dự án cho phép.'}),
    setup, tests,
    field('Thời gian tối đa mỗi lệnh (giây)', 'automation_timeout_seconds', {
      type: 'number', min: 1, step: 1, required: true, value: config.timeout_seconds,
    }),
    field('Số vòng sửa sau khi kiểm tra lỗi', 'automation_max_fix_rounds', {
      type: 'number', min: 0, max: 3, step: 1, required: true, value: config.max_fix_rounds,
      hint: 'Từ 0 đến 3. Mỗi vòng dùng kết quả kiểm tra thực tế để sửa và chạy lại.',
    }));
  section.classList.add('automation-settings');
  return section;
}

function parseAutomationCommands(value, label) {
  if (!String(value ?? '').trim()) return [];
  let commands;
  try {
    commands = JSON.parse(value);
  } catch {
    throw new Error(label + ': nhập JSON hợp lệ, ví dụ [["python", "-m", "pytest"]].');
  }
  if (!Array.isArray(commands) || commands.some((argv) => !Array.isArray(argv) || !argv.length ||
      argv.some((argument) => typeof argument !== 'string' || argument.includes('\0')) || !argv[0].trim())) {
    throw new Error(label + ': dùng mảng các lệnh argv, mỗi lệnh gồm các chuỗi tên chương trình và tham số. Không dùng chuỗi shell.');
  }
  return commands;
}

function automationPayload(data, previous) {
  const timeout = Number(data.get('automation_timeout_seconds'));
  const rounds = Number(data.get('automation_max_fix_rounds'));
  const workdir = String(data.get('automation_workdir') ?? '').trim();
  const paths = String(data.get('automation_allowed_paths') ?? '').split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
  const reviewers = [];
  const seenReviewers = new Set();
  for (const reviewer of String(data.get('automation_reviewers') ?? '').split(/\r?\n/).map((value) => value.trim()).filter(Boolean)) {
    if (!/^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/.test(reviewer)) {
      throw new Error('Reviewer GitHub: mỗi dòng một username hợp lệ, tối đa 39 ký tự; không nhập @ hoặc URL.');
    }
    if (!seenReviewers.has(reviewer.toLowerCase())) reviewers.push(reviewer);
    seenReviewers.add(reviewer.toLowerCase());
  }
  if (!workdir || !paths.length) throw new Error('Nhập thư mục chạy lệnh và phạm vi file được sửa cho DW-A01.');
  if (!Number.isInteger(timeout) || timeout < 1) throw new Error('Thời gian mỗi lệnh phải là số nguyên lớn hơn 0.');
  if (!Number.isInteger(rounds) || rounds < 0 || rounds > 3) throw new Error('Số vòng sửa phải là số nguyên từ 0 đến 3.');
  return {
    ...automationDefaults, ...previous,
    enabled: data.has('automation_enabled'), base_branch: String(data.get('automation_base_branch') ?? '').trim(),
    workdir, allowed_paths: paths,
    setup_commands: parseAutomationCommands(data.get('automation_setup_commands'), 'Lệnh chuẩn bị'),
    test_commands: parseAutomationCommands(data.get('automation_test_commands'), 'Lệnh kiểm tra'),
    timeout_seconds: timeout, max_fix_rounds: rounds,
    monitor_reviews: data.has('automation_monitor_reviews'), reviewers,
  };
}

function actionsFields(project) {
  const config = project?.actions;
  const section = details('DW-A02 theo dõi GitHub Actions',
    field('Cho phép DW-A02 nhận run lỗi từ GitHub Actions', 'actions_enabled', {
      type: 'checkbox', value: config?.enabled ?? true,
      hint: 'Theo dõi run mới từ khi gán kho GitHub. Dự án cần bật tự theo dõi, phối hợp trong đội và DW-A02 đang hoạt động.',
    }),
    field('Workflow ID GitHub Actions', 'actions_workflow_ids', {
      multiline: true, rows: 3, value: config?.workflow_ids?.join('\n') ?? '',
      hint: 'Mỗi dòng một ID là số nguyên dương, tối đa 50 ID. Để trống để theo dõi tất cả workflow trong repo.',
    }));
  section.classList.add('automation-settings');
  return section;
}

function actionsPayload(data) {
  const lines = String(data.get('actions_workflow_ids') ?? '').split(/\r?\n/)
    .map((line) => line.trim()).filter(Boolean);
  const unique = new Set();
  for (const line of lines) {
    const digits = line.replace(/^0+/, '');
    if (!/^[1-9]\d{0,18}$/.test(digits) || BigInt(digits) > 9223372036854775807n) {
      throw new Error('Workflow ID GitHub Actions cần là số nguyên dương hợp lệ, mỗi dòng một ID.');
    }
    unique.add(digits);
  }
  if (unique.size > 50) throw new Error('Nhập tối đa 50 workflow ID GitHub Actions.');
  const workflow_ids = [...unique].map((id) => {
    const number = Number(id);
    if (Number.isSafeInteger(number)) return number;
    if (typeof JSON.rawJSON === 'function') return JSON.rawJSON(id);
    throw new Error('Trình duyệt cần được cập nhật để lưu workflow ID dài này.');
  });
  return {enabled: data.has('actions_enabled'), workflow_ids};
}

function editProject(project = null) {
  const publish = field('DW-T02 tự cập nhật bug trên GitHub', 'bug_autopublish', {
    type: 'checkbox', value: project?.bug_autopublish ?? true,
  });
  const kind = field('Bàn giao bug cho', 'bug_handoff_kind', {
    choices: [['dw', 'Nhân viên số'], ['github', 'Người dùng GitHub']], value: project?.bug_handoff_kind ?? 'dw',
  });
  const destination = project?.bug_handoff_target ?? 'DW-L01';
  const dw = field('Nhân viên số nhận bàn giao', 'bug_handoff_dw', {
    choices: handoffWorkers.map((id) => [id, id]),
    value: project?.bug_handoff_kind === 'github' ? 'DW-L01' : destination,
    hint: 'Nhân viên nhận bàn giao cần đang hoạt động trong dự án.',
  });
  const github = field('Tên người dùng GitHub', 'bug_handoff_github', {
    value: project?.bug_handoff_kind === 'github' ? destination : '', maxLength: 39,
    hint: 'Nhập username có thể được giao issue trong kho của dự án.',
  });
  const publishInput = publish.querySelector('input');
  const kindSelect = kind.querySelector('select');
  function updateDestination() {
    kind.hidden = !publishInput.checked;
    kindSelect.required = publishInput.checked;
    for (const [wrapper, selected] of [[dw, 'dw'], [github, 'github']]) {
      wrapper.hidden = !publishInput.checked || kindSelect.value !== selected;
      wrapper.querySelector('input, select').required = !wrapper.hidden;
    }
  }
  publishInput.addEventListener('change', updateDestination);
  kindSelect.addEventListener('change', updateDestination);
  updateDestination();
  const routes = details('Tuyến bàn giao của 6 nhân viên số',
    node('p', 'Tuyến tự động chọn đồng nghiệp theo kết quả chuyên môn. Tuyến cố định chuyển phần việc đến người nhận đã chọn.', 'muted field-hint'),
    ...teamWorkers.map((id) => teamRouteFields(id, project)));
  routes.classList.add('route-settings');
  const bugSettings = details('Cấu hình bug DW-T02', publish,
    node('p', 'DW-T02 cập nhật báo cáo chuẩn hóa trên issue khi đủ thông tin. Tuyến tự động của DW-T02 dùng người nhận dưới đây.', 'muted field-hint'),
    kind, dw, github);

  openEditor(project ? 'Cấu hình dự án' : 'Tạo dự án', [
    field('Tên dự án', 'name', {value: project?.name, required: true, maxLength: 150}),
    field('Kho GitHub', 'repo', {value: project?.repo, maxLength: 250,
      hint: 'Định dạng owner/repo. Có thể bổ sung sau khi chuẩn bị dự án.'}),
    field('Ghi chú framework kiểm thử', 'framework_notes', {multiline: true, rows: 2, value: project?.framework_notes, maxLength: 20000}),
    field('Tự theo dõi và làm việc', 'auto_sync', {type: 'checkbox', value: project?.auto_sync ?? true}),
    field('Chu kỳ kiểm tra (giây)', 'monitor_interval_seconds', {
      type: 'number', value: project?.monitor_interval_seconds ?? 60, min: 10, max: 3600, required: true,
      hint: 'DW nhận diện việc từ nhãn thông thường và các mục mô tả issue. Có thể dùng nhãn dw:* để chỉ định đích danh.',
    }),
    field('Đội ngũ tự phối hợp và bàn giao', 'team_autonomy', {type: 'checkbox', value: project?.team_autonomy ?? true,
      hint: 'DW tự tiếp nhận phần việc tiếp theo theo tuyến của dự án; người duyệt nhận các bước cần đánh giá.'}),
    automationFields(project), actionsFields(project), routes, bugSettings,
  ], project ? 'Lưu cấu hình' : 'Tạo dự án', async (data) => {
    const payload = {
      name: data.get('name').trim(),
      repo: data.get('repo').trim(),
      framework_notes: data.get('framework_notes').trim(),
      auto_sync: data.has('auto_sync'),
      team_autonomy: data.has('team_autonomy'),
      handoff_routes: {},
      monitor_interval_seconds: Number(data.get('monitor_interval_seconds')),
      bug_autopublish: data.has('bug_autopublish'),
      bug_handoff_kind: project?.bug_handoff_kind ?? 'dw',
      bug_handoff_target: destination,
      automation: automationPayload(data, project?.automation),
      actions: actionsPayload(data),
    };
    for (const id of teamWorkers) {
      const routeKind = data.get('route_kind_' + id);
      const target = routeKind === 'auto' ? '' : String(data.get('route_' + routeKind + '_' + id) ?? '').trim();
      if (!Object.hasOwn(routeKinds, routeKind)) throw new Error('Chọn cách bàn giao cho ' + id + '.');
      if (routeKind !== 'auto' && !target) throw new Error('Chọn người nhận bàn giao cho ' + id + '.');
      payload.handoff_routes[id] = {kind: routeKind, target};
    }
    if (payload.bug_autopublish) {
      payload.bug_handoff_kind = data.get('bug_handoff_kind');
      payload.bug_handoff_target = data.get('bug_handoff_' + payload.bug_handoff_kind).trim();
      if (!payload.bug_handoff_target) throw new Error('Nhập người nhận bàn giao bug.');
    }
    if (!payload.name) throw new Error('Nhập tên dự án.');
    const saved = await api(project ? projectPath('', project) : '/api/projects', project ? 'PATCH' : 'POST', payload);
    if (!project) await loadViewer();
    await loadProjects(saved.id);
    notify(project ? 'Đã lưu cấu hình dự án.' : 'Đã tạo dự án.');
  });
}

function editWorker(worker) {
  const fields = appointments.map(([name, label, role]) => {
    const users = state.users.filter((user) => userHas(user, role));
    return field(label, name, {
      required: true, value: worker[name], choices: users.map((user) => [user.id, user.name]),
      hint: users.length ? '' : 'Chưa có tài khoản phù hợp cho trách nhiệm này trong dự án.',
    });
  });
  fields.push(field('SLA (giờ)', 'sla_hours', {type: 'number', required: true, min: .1, max: 168, step: 'any', value: worker.sla_hours ?? 4}));
  if (worker.state !== 'draft') {
    fields.unshift(node('p', 'Lưu bổ nhiệm sẽ kích hoạt phiên bản mới và thay thế các công việc đang xử lý theo bổ nhiệm cũ.', 'muted'));
  }
  openEditor((worker.employee_name ?? worker.id) + ' · Bổ nhiệm', fields, worker.state === 'draft' ? 'Xác nhận bổ nhiệm' : 'Lưu bổ nhiệm', async (data) => {
    const payload = Object.fromEntries(appointments.map(([name]) => {
      const id = data.get(name);
      return [name, state.users.find((user) => String(user.id) === id)?.id ?? id];
    }));
    payload.sla_hours = Number(data.get('sla_hours'));
    await api(projectPath('/workers/' + encodeURIComponent(worker.id) + '/commission'), 'POST', payload);
    await loadProject();
    notify('Đã lưu bổ nhiệm cho ' + worker.id + '.');
  });
}

function createManual() {
  const workers = state.workers.filter((worker) => worker.state === 'active');
  const workerField = field('Nhân viên số', 'worker_id', {
    required: true, choices: workers.map((worker) => [worker.id, (worker.employee_name ?? worker.name) + ' · ' + worker.id]),
  });
  const hint = node('p', null, 'muted');
  hint.hidden = true;
  const approved = field('Test case đã được duyệt', 'approved_testcase', {type: 'checkbox'});
  approved.hidden = true;
  workerField.querySelector('select').addEventListener('change', (event) => {
    const worker = workers.find((candidate) => candidate.id === event.target.value);
    hint.textContent = worker?.input_hint ?? '';
    hint.hidden = !worker?.input_hint;
    approved.hidden = worker?.id !== 'DW-A01';
  });
  openEditor('Tạo công việc thủ công', [
    workerField, hint, field('Tiêu đề', 'title', {required: true, maxLength: 250}),
    field('Nội dung đầu vào', 'body', {multiline: true, required: true, rows: 7, maxLength: 60000}), approved,
  ], 'Đưa vào hàng đợi', async (data) => {
    const payload = {
      worker_id: data.get('worker_id'), title: data.get('title').trim(), body: data.get('body').trim(),
      approved_testcase: data.get('worker_id') === 'DW-A01' && data.has('approved_testcase'),
    };
    if (!payload.title || !payload.body) throw new Error('Nhập tiêu đề và nội dung công việc.');
    await api(projectPath('/jobs'), 'POST', payload);
    await loadProject();
    notify('Đã đưa công việc vào hàng đợi.');
  });
}

function sourceLink(value) {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    const link = node('a', 'Mở nguồn');
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  } catch {
    return null;
  }
}

function pullRequestUrl(value) {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.hostname !== 'github.com' || url.port || url.username || url.password ||
        !/^\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/pull\/[1-9]\d*\/?$/.test(url.pathname)) return null;
    return url.href;
  } catch {
    return null;
  }
}

function pullRequestReviewUrl(value, execution = {}) {
  if (!pullRequestUrl(value)) return null;
  const url = new URL(value);
  if (url.search || !/^#(?:pullrequestreview-[1-9]\d*|discussion_r[1-9]\d*)$/.test(url.hash)) return null;
  const path = url.pathname.replace(/\/$/, '');
  const parts = path.split('/');
  if (execution.repo && parts.slice(1, 3).join('/').toLowerCase() !== String(execution.repo).toLowerCase()) return null;
  if (execution.pr_number && parts[4] !== String(execution.pr_number)) return null;
  const boundPr = pullRequestUrl(execution.pr_url);
  if (boundPr && path.toLowerCase() !== new URL(boundPr).pathname.replace(/\/$/, '').toLowerCase()) return null;
  return url.href;
}

function actionsJobMatchesRun(job, run) {
  return job && job.run_id === run.id && job.attempt === run.attempt && job.head_sha === run.head_sha;
}

function actionsUrl(value, run, job = null) {
  const repo = typeof run?.repo === 'string' && run.repo.toLowerCase();
  if (typeof value !== 'string' ||
      !/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/(?!\.{1,2}$)[a-z0-9_.-]{1,100}$/.test(repo || '') ||
      !/^[1-9]\d*$/.test(String(run.id))) return null;
  const root = 'https://github.com/' + repo;
  const canonicalRun = root + '/actions/runs/' + run.id;
  const lower = value.toLowerCase();
  if (!job) return lower === canonicalRun ? value : null;
  if (!actionsJobMatchesRun(job, run) || !/^[1-9]\d*$/.test(String(job.id))) return null;
  const paths = [canonicalRun + '/job/' + job.id, root + '/runs/' + run.id + '/jobs/' + job.id];
  return paths.includes(lower) ? value : null;
}

function actionsLink(value, run, label, job = null) {
  const url = actionsUrl(value, run, job);
  if (!url) return null;
  const link = node('a', label, 'button');
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  return link;
}

function githubReviewLink(value, execution) {
  const url = pullRequestReviewUrl(value, execution);
  if (!url) return null;
  const fragment = new URL(url).hash;
  const inline = fragment.startsWith('#discussion_r');
  const link = node('a', (inline ? 'Mở nhận xét #' : 'Mở review #') + fragment.replace(/^#(?:discussion_r|pullrequestreview-)/, ''), 'button');
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  return link;
}

function reviewWatchBlock(watch, events = [], execution = {}) {
  const reviews = Array.isArray(events) ? events.filter((entry) => entry && typeof entry === 'object') : [];
  if (!watch && !reviews.length) return null;
  const section = node('section', null, 'pr-review-watch');
  const heading = node('div', null, 'automation-run-heading');
  heading.append(node('h4', 'Theo dõi GitHub PR review'));
  if (watch) heading.append(badge(watch.status, reviewWatchStates));
  section.append(heading);
  if (watch) {
    const metadata = node('dl', null, 'job-meta review-watch-meta');
    const reviewers = Array.isArray(watch.reviewers) ? watch.reviewers.filter((reviewer) => typeof reviewer === 'string') : [];
    const pending = Number.isInteger(watch.pending_count) && watch.pending_count >= 0 ? watch.pending_count : '—';
    const fields = [
      ['Lần đọc gần nhất', watch.last_checked ? date(watch.last_checked) : 'Chưa đọc'],
      ['Yêu cầu chờ', pending], ['Reviewer', reviewers.length ? reviewers.map((reviewer) => '@' + reviewer).join(', ') : 'Chưa ghi nhận'],
    ];
    if (watch.head_sha) fields.push(['Commit đã đọc', watch.head_sha]);
    for (const [label, value] of fields) {
      const item = node('div');
      item.append(node('dt', label), node('dd', value));
      metadata.append(item);
    }
    section.append(metadata);
    if (watch.last_error) section.append(node('p', watch.last_error, 'form-error'));
    if (watch.status === 'approved') {
      section.append(node('p', 'Đã ghi nhận review chấp thuận. Trạng thái này chưa xác nhận PR đã merge hoặc đã thỏa mọi điều kiện bảo vệ nhánh.', 'muted field-hint'));
    }
  }
  const urls = new Set([
    ...(Array.isArray(watch?.review_urls) ? watch.review_urls : []), ...reviews.map((review) => review.url),
  ].map((url) => pullRequestReviewUrl(url, execution)).filter(Boolean));
  if (urls.size) {
    const links = node('ul', null, 'review-links');
    for (const url of urls) {
      const item = node('li');
      item.append(githubReviewLink(url, execution));
      links.append(item);
    }
    section.append(links);
  }
  section.append(node('p', 'DW chỉ tự sửa theo review yêu cầu thay đổi từ người được tin cậy và không tự merge PR.', 'muted field-hint'));
  if (reviews.length) {
    const list = node('ol', null, 'review-events');
    for (const review of reviews) {
      const item = node('li');
      const title = node('div', null, 'automation-check-heading');
      title.append(node('strong', review.author ? '@' + review.author : 'Chưa rõ reviewer'),
        node('span', githubReviewStates[review.state] ?? review.state ?? 'Chưa rõ trạng thái', 'muted'));
      item.append(title, node('p', date(review.submitted_at), 'muted field-hint'));
      if (review.body_excerpt) item.append(node('p', review.body_excerpt, 'review-excerpt'));
      const evidence = [];
      if (review.commit_id) evidence.push('Commit: ' + review.commit_id);
      if (Number.isInteger(review.inline_count) && review.inline_count >= 0) evidence.push('Nhận xét trong code: ' + review.inline_count);
      if (review.disposition) evidence.push('Xử lý: ' + ({pending:'Chờ tiếp nhận',queued:'Đã giao A01',applied:'Đã sửa và kiểm tra',ignored:'Không kích hoạt xử lý',revoked:'Đã rút',held:'Cần đối soát'}[review.disposition] ?? review.disposition));
      if (evidence.length) item.append(node('p', evidence.join(' · '), 'muted field-hint'));
      const link = githubReviewLink(review.url, execution);
      if (link) item.append(link);
      list.append(item);
    }
    section.append(details('Review GitHub đã ghi nhận (' + reviews.length + ')', list));
  }
  return section;
}

function checkLogUrl(value, jobId) {
  if (!value || jobId == null) return null;
  try {
    const url = new URL(value, window.location.origin);
    if (url.origin !== window.location.origin || url.username || url.password ||
        !url.pathname.startsWith(jobPath(jobId) + '/')) return null;
    return url.pathname + url.search;
  } catch {
    return null;
  }
}

function checkOutcome(check) {
  if (check.status === 'passed') return check.exit_code === 0 ? 'passed' : check.exit_code == null ? 'blocked' : 'failed';
  return Object.hasOwn(checkStates, check.status) ? check.status : 'blocked';
}

function automationCheck(check, jobId, index) {
  const item = node('li', null, 'automation-check');
  const heading = node('div', null, 'automation-check-heading');
  heading.append(node('strong', (check.kind === 'setup' ? 'Chuẩn bị' : 'Kiểm tra') + ' ' + (index + 1)),
    badge(checkOutcome(check), checkStates));
  const outcome = ['Mã thoát: ' + (check.exit_code == null ? 'chưa có' : check.exit_code)];
  if (check.revision_round != null) outcome.push('Lượt sửa theo review: ' + check.revision_round);
  if (check.fix_round != null) outcome.push('Vòng sửa lỗi test: ' + check.fix_round);
  if (Number.isFinite(check.duration_seconds)) outcome.push(numberFormat.format(check.duration_seconds) + ' giây');
  const command = node('pre', JSON.stringify(check.argv ?? []), 'formatted check-command');
  command.setAttribute('aria-label', 'Lệnh đã chạy theo argv');
  const logText = node('pre', check.tail || 'Chưa có nội dung nhật ký được ghi nhận.', 'formatted check-log');
  const log = details('Nhật ký lệnh', logText);
  const logUrl = checkLogUrl(check.log_url, jobId);
  if (logUrl) {
    const feedback = node('p', '', 'muted field-hint');
    feedback.setAttribute('role', 'status');
    const load = button('Xem nhật ký đã lưu', (event) => whileBusy(event.currentTarget, async () => {
      feedback.textContent = 'Đang tải nhật ký…';
      feedback.classList.remove('form-error');
      try {
        const response = await fetch(logUrl, {cache: 'no-store'});
        if (!response.ok) {
          if (response.status === 401) showLogin();
          throw new Error('Không tải được nhật ký (' + response.status + ').');
        }
        logText.textContent = (await response.text()).slice(-20000) || 'Nhật ký trống.';
        feedback.textContent = 'Nhật ký đã được che dữ liệu nhạy cảm.';
      } catch (error) {
        feedback.textContent = error.message;
        feedback.classList.add('form-error');
      }
    }));
    log.append(load, feedback);
  }
  item.append(heading, command, node('p', outcome.join(' · '), 'muted check-outcome'), log);
  return item;
}

function automationRunBlock(execution, jobId, historical = false, prReviews = null) {
  const section = node('section', null, 'automation-run');
  const heading = node('div', null, 'automation-run-heading');
  heading.append(node(historical ? 'h4' : 'h3', historical ? 'Lần chạy gắn với phiên bản' : 'Triển khai automation'),
    badge(execution.phase, automationPhases));
  section.append(heading);
  const url = pullRequestUrl(execution.pr_url);
  if (url) {
    const link = node('a', (execution.pr_draft ? 'Mở draft PR' : 'Mở PR') +
      (execution.pr_number ? ' #' + execution.pr_number : ''), 'button primary');
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    section.append(link);
  }
  const metadata = node('dl', null, 'job-meta execution-meta');
  const fields = [['Repo', execution.repo], ['Nhánh thay đổi', execution.branch],
    ['Nhánh gốc', execution.base_branch], ['Vòng sửa', execution.fix_round ?? 0]];
  if (execution.revision_round != null) fields.push(['Lượt sửa theo review', execution.revision_round]);
  if (execution.commit_sha) fields.push(['Commit', execution.commit_sha]);
  else if (execution.base_commit) fields.push(['Commit gốc', execution.base_commit]);
  for (const [label, value] of fields) {
    if (value == null || value === '') continue;
    const item = node('div');
    item.append(node('dt', label), node('dd', value));
    metadata.append(item);
  }
  if (metadata.childElementCount) section.append(metadata);
  if (execution.last_error) section.append(node('p', execution.last_error, 'form-error'));
  if (!historical) {
    const reviewWatch = reviewWatchBlock(execution.review_watch ?? prReviews?.watch, prReviews?.events, execution);
    if (reviewWatch) section.append(reviewWatch);
  }
  const checks = Array.isArray(execution.checks) ? execution.checks : [];
  const tests = checks.filter((check) => check.kind === 'test');
  if (!tests.length) section.append(node('p', 'Chưa có kết quả chạy test được ghi nhận.', 'muted'));
  else if (Object.hasOwn(checkStates, execution.test_status)) {
    section.append(node('p', 'Kết quả test gần nhất: ' + checkStates[execution.test_status] + '.', 'result-summary'));
  }
  if (execution.pr_draft && tests.some((check) => ['failed', 'timeout'].includes(checkOutcome(check)))) {
    section.append(node('p', 'Draft PR giữ thay đổi và bằng chứng kiểm tra còn lỗi để DW-A02 phân tích và người duyệt theo dõi.', 'automation-note'));
  }
  if (checks.length) {
    const list = node('ol', null, 'automation-checks');
    list.append(...checks.map((check, index) => automationCheck(check, jobId, index)));
    section.append(list);
  }
  return section;
}

function actionsEvidenceJob(job, source) {
  const item = node('li', null, 'automation-check ci-job');
  const heading = node('div', null, 'automation-check-heading');
  heading.append(node('strong', job.name || 'Job #' + job.id),
    badge(job.conclusion ?? job.status, actionsStates));
  item.append(heading);
  const link = actionsLink(job.url, source, 'Mở job trên GitHub', job);
  if (link) item.append(link);

  const failed = actionsFailures.has(job.conclusion);
  const failedSteps = (Array.isArray(job.steps) ? job.steps : [])
    .filter((step) => actionsFailures.has(step?.conclusion));
  if (failedSteps.length) {
    const list = node('ul', null, 'ci-failed-steps');
    for (const step of failedSteps) {
      const row = node('li');
      row.append(node('span', 'Bước ' + step.number + ' · ' + step.name),
        badge(step.conclusion, actionsStates));
      list.append(row);
    }
    item.append(list);
  } else if (failed) {
    item.append(node('p', 'GitHub chưa ghi nhận bước lỗi cho job này.', 'muted field-hint'));
  }

  const log = job.log;
  const availability = log?.status;
  const label = availability === 'truncated' ? 'Nhật ký GitHub đã được rút gọn.'
    : availability !== 'available' ? 'Không có nhật ký GitHub cho job này.' : '';
  const notice = [label, log?.error].filter(Boolean).join(' ');
  if (notice) item.append(node('p', notice, 'muted field-hint ci-log-availability'));
  if (availability === 'available' || availability === 'truncated') {
    const content = node('pre', log.text || 'Nhật ký trống.', 'formatted');
    content.tabIndex = 0;
    const disclosure = details('Nhật ký GitHub của job', content);
    disclosure.classList.add('ci-log');
    item.append(disclosure);
  }
  return item;
}

function actionsEvidenceBlock(source, evidence) {
  const section = node('section', null, 'automation-run ci-evidence');
  const heading = node('div', null, 'automation-run-heading');
  heading.append(node('h3', 'Bằng chứng GitHub Actions'), badge(source.conclusion ?? source.status, actionsStates));
  section.append(heading, node('p', 'Bằng chứng đã thu thập từ lần chạy trên GitHub Actions.', 'muted field-hint'));
  const link = actionsLink(source.url, source, 'Mở run trên GitHub');
  if (link) section.append(link);

  const fork = typeof source.head_repo === 'string' && typeof source.repo === 'string' &&
    source.head_repo.toLowerCase() !== source.repo.toLowerCase();
  const metadata = node('dl', null, 'job-meta execution-meta');
  for (const [label, value] of [
    ['Run', '#' + source.id], ['Lần chạy', source.attempt],
    ['Workflow', source.name ? source.name + ' · #' + source.workflow_id : source.workflow_id],
    ['Kho chạy workflow', source.repo], [fork ? 'Kho nguồn (fork)' : 'Kho nguồn', source.head_repo],
    ['Nhánh nguồn', source.branch], ['Commit', source.head_sha], ['Sự kiện', source.event],
    ['Cập nhật trên GitHub', source.updated_at ? date(source.updated_at) : null],
  ]) {
    if (value == null || value === '') continue;
    const field = node('div');
    field.append(node('dt', label), node('dd', value));
    metadata.append(field);
  }
  section.append(metadata);
  const jobs = Array.isArray(evidence?.jobs) ? evidence.jobs : [];
  const matched = jobs.filter((job) => actionsJobMatchesRun(job, source));
  if (evidence?.jobs_total > matched.length) {
    section.append(node('p', 'Có bằng chứng cho ' + matched.length + ' / ' + evidence.jobs_total + ' job.', 'muted field-hint'));
  }
  if (evidence?.logs_omitted > 0) {
    section.append(node('p', 'Đã bỏ qua nhật ký của ' + evidence.logs_omitted + ' job do giới hạn thu thập.', 'muted field-hint'));
  }
  if (!matched.length) {
    section.append(node('p', 'Chưa có bằng chứng job khớp với lần chạy này.', 'muted'));
    return section;
  }

  const failed = node('ul', null, 'automation-checks ci-jobs');
  const other = node('ul', null, 'automation-checks ci-jobs');
  for (const job of matched) {
    const list = actionsFailures.has(job.conclusion) ? failed : other;
    list.append(actionsEvidenceJob(job, source));
  }
  if (failed.childElementCount) section.append(failed);
  if (other.childElementCount) {
    section.append(details('Các job khác (' + other.childElementCount + ')', other));
  }
  return section;
}

function details(title, ...content) {
  const section = node('details', null, 'detail-block');
  section.append(node('summary', title), ...content);
  return section;
}

function resultList(label, entries) {
  const section = node('section', null, 'result-list');
  section.append(node('h4', label));
  if (entries?.length) {
    const list = node('ul');
    list.append(...entries.map((entry) => node('li', entry)));
    section.append(list);
  } else {
    section.append(node('p', 'Không có mục nào.', 'muted'));
  }
  return section;
}

function artifactBlock(artifact, open, jobId) {
  const {result} = artifact;
  const label = 'Phiên bản ' + artifact.version + ' · ' + date(artifact.created_at) +
    (artifact.decision ? ' · ' + (artifactDecisions[artifact.decision] ?? artifact.decision) : '');
  const section = details(label, node('p', result.summary, 'result-summary'),
    node('pre', result.markdown, 'formatted'),
    resultList('Thông tin cần bổ sung', result.missing_information),
    resultList('Dẫn chứng', result.evidence));
  if (result.team_decision?.outcome || result.team_decision?.reason) {
    const decision = node('section', null, 'team-decision');
    decision.append(node('h4', 'Quyết định chuyên môn của DW'));
    if (result.team_decision.outcome) decision.append(node('p', teamOutcomes[result.team_decision.outcome] ?? result.team_decision.outcome, 'result-summary'));
    if (result.team_decision.reason) decision.append(node('p', result.team_decision.reason));
    section.insertBefore(decision, section.children[2]);
  }
  if (result.execution) section.append(details('Bằng chứng chạy của phiên bản', automationRunBlock(result.execution, jobId, true)));
  if (artifact.context && Object.keys(artifact.context).length) {
    section.append(details('Bối cảnh làm việc của phiên bản này', node('pre', readable(artifact.context), 'formatted')));
  }
  section.open = open;
  return section;
}

function auditBlock(audit) {
  if (!audit.length) return details('Lịch sử xử lý', node('p', 'Chưa có sự kiện.', 'muted'));
  const list = node('ol', null, 'audit-list');
  for (const event of audit) {
    const item = node('li');
    const actor = event.actor ?? event.actor_id ?? event.user_id;
    const occurrence = event.event ?? event.action ?? event.type;
    const fields = event.detail ?? event.details;
    item.append(node('strong', auditLabels[occurrence] ?? occurrence ?? 'Sự kiện'), node('p', [
      date(event.created_at ?? event.timestamp ?? event.at),
      actor ? personName(actor) : '',
    ].filter(Boolean).join(' · '), 'muted'));
    if (fields && Object.keys(fields).length) item.append(node('pre', readable(fields), 'formatted'));
    list.append(item);
  }
  return details('Lịch sử xử lý (' + audit.length + ')', list);
}

async function openJob(id) {
  const dialog = byId('job-dialog');
  state.openJobId = id;
  const request = ++state.detailRequest;
  const body = byId('job-detail');
  byId('job-title').textContent = 'Chi tiết công việc';
  body.replaceChildren(node('p', 'Đang tải công việc…', 'muted'));
  if (!dialog.open) dialog.showModal();
  try {
    const detail = await api(jobPath(id));
    if (request === state.detailRequest && dialog.open) renderJob(detail);
  } catch (error) {
    if (request === state.detailRequest && dialog.open) body.replaceChildren(node('p', error.message, 'form-error'));
  }
}

function renderJob({job, artifacts, audit, handoffs = [], automation_run = null, pr_reviews = null}) {
  byId('job-title').textContent = job.title;
  const body = byId('job-detail');
  const overview = node('div', null, 'job-overview');
  const employee = state.employees.find((entry) => entry.id === job.worker_id);
  overview.append(node('span', employee?.name ?? job.worker_id, 'worker-id'), badge(job.status, statuses),
    node('span', sources[job.source_kind] ?? job.source_kind, 'muted'));
  const ciSource = job.input?.ci_source;
  const link = ciSource || job.source_kind === 'github_actions' ? null : sourceLink(job.source_url);
  if (link) overview.append(link);
  const metadata = node('dl', null, 'job-meta');
  for (const [label, value] of [
    ['Mã công việc', job.id], ['Người duyệt', personName(job.validator)], ['Hạn xử lý', date(job.due_at)],
    ['Đã tạo', date(job.created_at)], ['Cập nhật', date(job.updated_at)], ['Lượt xử lý', job.attempts ?? '—'],
  ]) {
    const item = node('div');
    item.append(node('dt', label), node('dd', value));
    metadata.append(item);
  }
  const refresh = button('Làm mới chi tiết', () => openJob(job.id));
  const actions = node('div', null, 'actions job-actions');
  const ordered = [...artifacts].sort((left, right) => right.version - left.version);
  const latest = ordered[0];
  const canForJob = (...roles) => roles.some((role) => userHas(state.user, role, job.project_id));
  const validator = canForJob('validator') && String(job.validator) === String(state.user.id);
  if (latest && job.status === 'awaiting_review' && validator) {
    actions.append(button(automation_run ? 'Đánh giá kết quả' : 'Đánh giá bản nháp', () => reviewJob(job, latest), 'button primary'));
  }
  if (job.status === 'approved' && (validator || canForJob('owner', 'assigner'))) {
    actions.append(button('Xác nhận hoàn tất', () => completeJob(job), 'button primary'));
  }
  if (['needs_input', 'exception'].includes(job.status) && canForJob('owner', 'assigner')) {
    actions.append(button(job.status === 'needs_input' ? 'Trả lời DW' : 'Khắc phục và tiếp tục', () => retryJob(job), 'button primary'));
  }
  if (latest) {
    const download = node('a', 'Tải Markdown', 'button');
    download.href = jobPath(job.id, '/export');
    download.download = '';
    actions.append(download);
  }
  actions.append(refresh);
  body.replaceChildren(overview, metadata, actions);
  if (job.error) body.append(node('p', job.error, 'form-error'));
  if (ciSource) body.append(actionsEvidenceBlock(ciSource, job.input?.ci_evidence));
  if (automation_run) body.append(automationRunBlock(automation_run, job.id, false, pr_reviews));
  else if (job.worker_id === 'DW-A01') {
    const snapshot = latest?.result.execution;
    if (snapshot) body.append(automationRunBlock(snapshot, job.id, false, pr_reviews));
    else body.append(node('p', job.source_kind === 'sample'
      ? 'Đầu vào mẫu chỉ tạo bản nháp automation để review; không chạy trên repo hoặc tạo PR.'
      : 'Chưa có bằng chứng chạy trên repo hoặc PR được ghi nhận cho công việc này. Bản nháp cần được review và xác minh trong dự án.', 'automation-note'));
  }
  if (handoffs.length) {
    const related = node('ul', null, 'handoff-list related-handoffs');
    related.append(...handoffs.map((item) => handoffCard(item, true)));
    body.append(profileSection('Phối hợp và bàn giao', related));
  }
  if (job.input != null) body.append(details('Nội dung đầu vào', node('pre', readable(job.input), 'formatted')));
  if (ordered.length) {
    body.append(node('h3', automation_run || latest?.result.execution ? 'Kết quả theo phiên bản' : 'Bản nháp theo phiên bản', 'detail-title'));
    body.append(...ordered.map((artifact, index) => artifactBlock(artifact, index === 0, job.id)));
  } else {
    body.append(node('p', 'Chưa có bản nháp.', 'muted'));
  }
  body.append(auditBlock(audit));
}

function minutesField() {
  return field('Thời gian thực hiện (phút)', 'minutes', {type: 'number', min: 0, max: 10000, step: 'any', value: 0, required: true});
}

async function jobMutation(job, path, payload, message) {
  await api(jobPath(job.id, path), 'POST', payload);
  await openJob(job.id);
  if (state.page === 'team') await loadEmployees();
  else await loadProject();
  if (byId('employee-dialog').open) await openEmployee(job.worker_id);
  notify(message);
}

function reviewJob(job, artifact) {
  const decision = field('Quyết định', 'decision', {required: true, choices: Object.entries(decisions)});
  const reason = field('Lý do hoặc ghi chú', 'reason', {multiline: true, maxLength: 10000,
    hint: 'Cần nhập lý do khi yêu cầu sửa hoặc từ chối.'});
  decision.querySelector('select').addEventListener('change', (event) => {
    reason.querySelector('textarea').required = ['revise', 'reject'].includes(event.target.value);
  });
  openEditor('Đánh giá phiên bản ' + artifact.version, [decision, reason, minutesField()], 'Lưu quyết định', (data) => {
    const payload = {
      artifact_id: artifact.id, decision: data.get('decision'), reason: data.get('reason').trim(),
      minutes: Number(data.get('minutes')),
    };
    if (payload.decision !== 'approve' && !payload.reason) throw new Error('Nhập lý do cho quyết định này.');
    return jobMutation(job, '/review', payload, 'Đã lưu quyết định đánh giá.');
  });
}

function completeJob(job) {
  openEditor('Xác nhận hoàn tất', [
    field('Ghi chú bàn giao', 'note', {multiline: true, required: true, maxLength: 10000}), minutesField(),
  ], 'Hoàn tất công việc', (data) => {
    const note = data.get('note').trim();
    if (!note) throw new Error('Nhập ghi chú bàn giao.');
    return jobMutation(job, '/complete', {note, minutes: Number(data.get('minutes'))}, 'Đã xác nhận hoàn tất.');
  });
}

function retryJob(job) {
  const required = job.status === 'needs_input';
  const fields = [field('Thông tin bổ sung', 'supplement', {multiline: true, required, rows: 7, maxLength: 20000})];
  if (job.worker_id === 'DW-A01') {
    if (job.source_kind === 'github' && required) {
      fields.unshift(node('p', 'Nếu test case đã được duyệt, thêm nhãn dw:approved-testcase vào issue nguồn rồi đồng bộ GitHub trong dự án.', 'muted'));
    } else if (job.source_kind !== 'github' && !job.input?.approved_testcase) {
      fields.push(field('Test case đã được duyệt', 'approved_testcase', {type: 'checkbox'}));
    }
  }
  openEditor('Bổ sung đầu vào', fields, 'Đưa lại vào hàng đợi', (data) => {
    const supplement = data.get('supplement').trim();
    if (required && !supplement) throw new Error('Nhập thông tin bổ sung.');
    const payload = {supplement};
    if (job.source_kind !== 'github' && data.has('approved_testcase')) payload.approved_testcase = true;
    return jobMutation(job, '/retry', payload, 'Đã đưa công việc trở lại hàng đợi.');
  });
}

function bindAction(id, action, busy = false) {
  const control = byId(id);
  control.addEventListener('click', () => run(() => busy ? whileBusy(control, action) : action()));
}

bindAction('new-project', () => editProject());
bindAction('team-tab', () => navigate('team'));
bindAction('projects-tab', () => navigate('projects'));
bindAction('inbox-tab', () => navigate('inbox'));
bindAction('handoffs-tab', () => navigate('handoffs'));
bindAction('refresh-handoffs', loadHandoffs, true);
bindAction('project-handoffs', async () => {
  const projectId = state.project?.id;
  await navigate('handoffs');
  byId('handoff-project-filter').value = projectId == null ? '' : String(projectId);
  renderHandoffs();
});
bindAction('refresh-team', loadEmployees, true);
bindAction('empty-create', () => editProject());
bindAction('edit-project', () => editProject(state.project));
bindAction('manual', createManual);
bindAction('refresh', () => loadProjects(), true);
bindAction('sync', async () => {
  const result = await api(projectPath('/sync'), 'POST');
  await loadProjects();
  notify('Đã đồng bộ GitHub. Tạo mới ' + result.created + ' · Bỏ qua ' + result.skipped + '.');
}, true);
bindAction('samples', () => {
  openEditor('Nạp đầu vào mẫu', [
    node('p', 'Giao một issue mẫu cục bộ cho mỗi nhân viên số đang được bổ nhiệm. Codex CLI sẽ xử lý các đầu vào này như các công việc khác.'),
  ], 'Nạp mẫu', async () => {
    const result = await api(projectPath('/samples'), 'POST');
    await loadProject();
    notify('Đã nạp đầu vào mẫu. Tạo mới ' + result.created + ' · Bỏ qua ' + result.skipped + '.');
  });
});
bindAction('logout', async () => {
  await api('/api/logout', 'POST');
  notify();
  showLogin();
}, true);

byId('editor-cancel').addEventListener('click', () => byId('editor').close());
byId('editor').addEventListener('cancel', (event) => {
  if (byId('editor-submit').disabled) event.preventDefault();
});
byId('editor-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const dialog = byId('editor');
  const control = byId('editor-submit');
  if (control.disabled) return;
  void whileBusy(control, async () => {
    const errorMessage = byId('editor-error');
    errorMessage.hidden = true;
    const cancel = byId('editor-cancel');
    const close = dialog.querySelector('.close');
    cancel.disabled = true;
    close.disabled = true;
    try {
      await saveEditor(new FormData(event.target));
      dialog.close();
    } catch (error) {
      if (error.status === 409 && byId('job-dialog').open) {
        const job = state.openJobId;
        if (job != null) await openJob(job);
      }
      errorMessage.textContent = error.message;
      errorMessage.hidden = false;
    } finally {
      cancel.disabled = false;
      close.disabled = false;
    }
  });
});

byId('login-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const token = byId('token');
  const submit = event.target.querySelector('button');
  if (submit.disabled) return;
  void run(() => whileBusy(submit, async () => {
    await api('/api/login', 'POST', {token: token.value.trim()});
    token.value = '';
    notify();
    await openWorkspace();
  }));
});

byId('project-select').addEventListener('change', (event) => {
  const project = state.projects.find((candidate) => String(candidate.id) === event.target.value);
  if (project) {
    byId('worker-filter').value = '';
    byId('status-filter').value = '';
    void run(() => loadProject(project));
  }
});
fillSelect(byId('status-filter'), Object.entries(statuses), 'Tất cả trạng thái');
byId('status-filter').addEventListener('change', renderQueue);
byId('worker-filter').addEventListener('change', renderQueue);
byId('handoff-project-filter').addEventListener('change', renderHandoffs);
byId('handoff-view-filter').addEventListener('change', renderHandoffs);

async function pollVisibleProject() {
  const {user, request, project} = state;
  const projects = await api('/api/projects');
  if (state.user !== user || state.request !== request || state.page !== 'projects' || readingDialog()) return;
  const selected = projects.find((entry) => String(entry.id) === String(project?.id));
  if (!selected) {
    if (!sameData(projects, state.projects)) await loadProjects();
    return;
  }
  if (!sameData(projects.map(({id, name}) => [id, name]), state.projects.map(({id, name}) => [id, name]))) {
    byId('project-select').replaceChildren(...projects.map((entry) => option(entry.id, entry.name)));
    byId('project-select').value = selected.id;
  }
  state.projects = projects;
  await loadProject(selected, true);
}

window.setInterval(async () => {
  if (!state.user || document.hidden || readingDialog() || polling) return;
  polling = true;
  try {
    const visible = state.page === 'projects' ? pollVisibleProject()
      : state.page === 'team' ? loadEmployees(true) : null;
    // Retry transient read failures on the next tick without replacing action feedback.
    await Promise.allSettled([loadInbox(true), loadHandoffs(true), visible]);
  } finally {
    polling = false;
  }
}, 5000);

void run(async () => {
  try {
    await openWorkspace();
  } catch (error) {
    if (error.status !== 401) {
      if (!state.user) showLogin();
      throw error;
    }
  }
});
