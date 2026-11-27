const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') {
    this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.hidden = false;
    this.classList = {toggle() {}, add() {}, remove() {}};
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener() {}
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  querySelector() { return new Element(); }
  querySelectorAll() { return []; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  reset() {}
  focus() {}
}

function harness() {
  const elements = new Map();
  const get = (id) => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
  const context = {window: {setInterval() {}}, Intl, console,
    fetch: () => new Promise(() => {}),
    document: {getElementById: get, createElement: (tag) => new Element(tag),
      querySelector: () => new Element(), querySelectorAll: () => [], addEventListener() {}, body: new Element()},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require('node:path').join(__dirname, '../public/app.js'), 'utf8'), context);
  return {context, get};
}

const text = (element) => [element.textContent ?? '', ...element.children.map(text)].join(' ');
const descendants = (element) => [element, ...element.children.flatMap(descendants)];

test('report download links preserve draft, failed-test and unverified distinctions', () => {
  const {context} = harness();
  const result = context.jobReportsBlock({id: 'job1'}, {items: [{version: 3, draft: true,
    job_status: 'needs_input', test_status: 'failed', verified: false}]});
  const content = text(result);
  assert.match(content, /Bản nháp/);
  assert.match(content, /Cần bổ sung/);
  assert.match(content, /Test: Không đạt/);
  assert.match(content, /Hồ sơ: Chưa xác minh/);
  const links = descendants(result).filter((element) => element.tagName === 'A');
  assert.deepEqual(links.map((link) => link.href), [
    '/api/jobs/job1/reports/md?version=3', '/api/jobs/job1/reports/html?version=3', '/api/jobs/job1/reports/zip?version=3']);
});

test('empty and failed report reads expose an actionable state without download links', () => {
  const {context} = harness();
  const empty = context.jobReportsBlock({id: 'queued'}, {items: []});
  assert.match(text(empty), /Chưa có báo cáo/);
  const failed = context.jobReportsBlock({id: 'done'}, {error: 'Service unavailable'});
  assert.match(text(failed), /Làm mới chi tiết để thử lại/);
  assert.equal(descendants(failed).filter((element) => element.tagName === 'A').length, 0);
});

test('late report and job responses cannot replace a newly selected job', async () => {
  const {context} = harness();
  context.requests = []; context.rendered = [];
  vm.runInContext('api = (path) => new Promise(resolve => requests.push({path, resolve})); renderJob = detail => rendered.push(detail.job.id);', context);
  const first = context.openJob('first');
  const second = context.openJob('second');
  context.requests[2].resolve({job: {id: 'second'}});
  context.requests[3].resolve({items: []});
  await second;
  context.requests[0].resolve({job: {id: 'first'}});
  context.requests[1].resolve({items: []});
  await first;
  assert.deepEqual(Array.from(context.rendered), ['second']);
});

test('a project report error removes any previous project archive link', () => {
  const {context, get} = harness();
  get('project-reports-download').href = '/api/projects/previous/reports.zip';
  get('project-reports-download').hidden = false;
  vm.runInContext('state.projectReports = {items: [], error: "Cannot read reports"};', context);
  context.renderProjectReports({id: 'new-project'});
  assert.equal(get('project-reports-download').hidden, true);
  assert.equal(get('project-reports-download').href, undefined);
  assert.match(get('project-reports-state').textContent, /Cannot read reports/);
});
