const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') { this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.value = ''; this.hidden = false; this.classList = {toggle() {}, add() {}, remove() {}}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute() {}
  removeAttribute() {}
  addEventListener() {}
  querySelectorAll() { return []; }
  close() { this.open = false; }
  showModal() { this.open = true; }
  reset() {}
  focus() {}
}

function harness() {
  const elements = new Map(), requests = [];
  const context = {
    window: {}, state: {user: {id: 'host', roles: ['owner'], projects: ['*']}, users: [], page: 'meetings'}, authEpoch: 1,
    document: {createElement: tag => new Element(tag), activeElement: null},
    byId(id) { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); },
    node(tag, value, className) { const element = new Element(tag); element.textContent = value; element.className = className; return element; },
    button(label, handler, className) { const element = context.node('button', label, className); element.handler = handler; return element; },
    option(value, label) { const element = context.node('option', label); element.value = value; return element; },
    date: value => value, personName: value => value, userHas: () => true, notify() {}, bindAction() {},
    run: action => action(), whileBusy: (_control, action) => action(),
    api(path, method, body) { return new Promise((resolve, reject) => requests.push({path, method, body, resolve, reject})); },
    FormData, console,
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require('node:path').join(__dirname, '../public/meetings.js'), 'utf8'), context);
  return {context, ui: context.window.DWMeetings, requests, elements};
}

const detail = id => ({meeting: {id, project_id: 'p', status: 'open', title: id}, participants: [], messages: [], actions: [], can_manage: true, max_rounds: 3});

test('a late room response cannot replace the room selected afterwards', async () => {
  const {ui, requests} = harness();
  const rendered = []; ui.renderRoom = () => rendered.push(ui.detail.meeting.id);
  const first = ui.open('first');
  const second = ui.open('second');
  requests[1].resolve(detail('second')); await second;
  requests[0].resolve(detail('first')); await first;
  assert.equal(ui.detail.meeting.id, 'second');
  assert.deepEqual(rendered, ['second']);
});

test('an in-flight room response is discarded on session reset', async () => {
  const {ui, context, requests} = harness();
  let renders = 0; ui.renderRoom = () => renders++;
  const pending = ui.open('private-room');
  ui.reset(); context.authEpoch++; context.state.user = {id: 'another-user'};
  requests[0].resolve(detail('private-room')); await pending;
  assert.equal(ui.detail, null);
  assert.equal(renders, 0);
});

test('leaving a room during a mutation restores controls in the new room', async () => {
  const {ui, requests} = harness();
  const rendered = []; ui.renderRoom = () => rendered.push({id: ui.detail.meeting.id, busy: ui.busy});
  ui.roomId = 'first'; ui.detail = detail('first');
  const mutation = ui.mutate('/messages', 'POST', {text: 'Hello'});
  const second = ui.open('second');
  requests[1].resolve(detail('second')); await second;
  requests[0].resolve(detail('first')); await mutation;
  assert.deepEqual(rendered.at(-1), {id: 'second', busy: false});
  assert.equal(ui.detail.meeting.id, 'second');
});

test('a read started during a mutation cannot replace its newer result', async () => {
  const {ui, requests} = harness(); ui.renderRoom = () => {};
  ui.roomId = 'room'; ui.detail = detail('room');
  const mutation = ui.mutate('/rounds', 'POST', {});
  const refresh = ui.refreshRoom();
  requests[0].resolve({...detail('room'), meeting: {...detail('room').meeting, current_round: 1}}); await mutation;
  requests[1].resolve(detail('room')); await refresh;
  assert.equal(ui.detail.meeting.current_round, 1);
});

test('a revoked room permission clears the previously visible transcript', async () => {
  const {ui, requests, elements, context} = harness(); ui.renderRoom = () => {};
  ui.roomId = 'room'; ui.detail = detail('room');
  const refresh = ui.refreshRoom();
  context.byId('meeting-transcript').append(new Element());
  requests[0].reject(Object.assign(new Error('Access denied'), {status: 403})); await refresh;
  assert.equal(ui.detail, null);
  assert.equal(elements.get('meeting-transcript').children.length, 0);
  assert.equal(elements.get('meeting-chat-form').hidden, true);
});

test('a forbidden mutation confirms read access before clearing the room', async () => {
  const {ui, requests} = harness(); ui.renderRoom = () => {};
  ui.roomId = 'room'; ui.detail = detail('room');
  const denied = Object.assign(new Error('Manager permission required'), {status: 403});
  const mutation = assert.rejects(ui.mutate('/rounds', 'POST', {}), denied);
  requests[0].reject(denied); await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests.length, 2);
  assert.equal(requests[1].path, '/api/meetings/room');
  requests[1].resolve({...detail('room'), can_manage: false}); await mutation;
  assert.equal(ui.detail.meeting.id, 'room');
  assert.equal(ui.detail.can_manage, false);
});

test('a forbidden mutation immediately clears the room when read access was revoked', async () => {
  const {ui, requests, context} = harness(); ui.renderRoom = () => {};
  ui.roomId = 'room'; ui.detail = detail('room');
  context.byId('meeting-transcript').append(new Element());
  const denied = Object.assign(new Error('Project permission revoked'), {status: 403});
  const mutation = assert.rejects(ui.mutate('/messages', 'POST', {text: 'Hello'}), denied);
  requests[0].reject(denied); await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests.length, 2);
  requests[1].reject(denied); await mutation;
  assert.equal(ui.detail, null);
  assert.equal(context.byId('meeting-transcript').children.length, 0);
  assert.equal(context.byId('meeting-chat-form').hidden, true);
});

test('model markup is displayed as text in the transcript', () => {
  const {ui} = harness();
  const malicious = '<img src=x onerror=alert(1)> Evidence & questions';
  const output = ui.message({id: 'm', kind: 'dw', worker_id: 'DW-T01', author_name: 'DW', text: malicious, created_at: 'now'});
  function find(element) { return element.textContent === malicious || element.children.some(find); }
  assert.ok(find(output));
  assert.ok(!('innerHTML' in output));
});
