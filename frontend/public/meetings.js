/* Native, project-scoped text meetings. All discussion content is rendered as text. */
(() => {
  'use strict';
  const roomStates = {open: 'Sẵn sàng trao đổi', round_running: 'Đội ngũ đang trao đổi', awaiting_host: 'Chờ chủ trì', concluded: 'Đã kết thúc'};
  const participantStates = {idle: 'Sẵn sàng', queued: 'Đang chờ lượt', thinking: 'Đang suy nghĩ', contributed: 'Đã đóng góp', failed: 'Chưa hoàn tất', cancelled: 'Đã dừng'};
  const setError = (id, error) => { const target = byId(id); target.textContent = error?.message ?? ''; target.hidden = !error; };
  const path = id => '/api/meetings/' + encodeURIComponent(id);
  const lines = value => value.split('\n').map(line => line.trim()).filter(Boolean);
  const scoped = (user, projectId) => user?.projects?.includes('*') || user?.projects?.some(id => String(id) === String(projectId));
  const labeled = (title, control) => { const label = node('label', null, 'field'); label.append(node('span', title), control); return label; };
  const ui = {
    version: 0, listRequest: 0, roomRequest: 0, createRequest: 0, createSubmission: 0, minutesRequest: 0, actionSequence: 0,
    items: [], projects: [], workers: [], actionWorkers: [], roomId: null, detail: null, busy: false, creating: false,
    checkpoint() { return {viewer: state.user, epoch: authEpoch, version: this.version}; },
    current(ticket) { return ticket.viewer === state.user && ticket.epoch === authEpoch && ticket.version === this.version; },
    reset() {
      this.version++; this.listRequest++; this.roomRequest++; this.createRequest++; this.createSubmission++; this.minutesRequest++;
      this.items = []; this.projects = []; this.workers = []; this.actionWorkers = []; this.roomId = null; this.detail = null; this.busy = false; this.creating = false;
      for (const id of ['meeting-create-dialog', 'meeting-minutes-dialog']) byId(id).close();
      for (const id of ['meeting-create-form', 'meeting-minutes-form', 'meeting-chat-form']) byId(id).reset();
      for (const control of byId('meeting-create-form').querySelectorAll('input,select,textarea')) control.disabled = false;
      for (const id of ['meeting-minutes-save','meeting-minutes-submit']) byId(id).disabled = false;
      for (const id of ['meeting-list','meeting-participants','meeting-transcript','meeting-minutes-preview','meeting-create-participants','meeting-action-rows','meeting-create-project','meeting-project-filter']) byId(id).replaceChildren();
      for (const id of ['meeting-room-title','meeting-room-meta','meeting-room-project','meeting-room-agenda','meeting-round-status','meeting-new-message','meetings-summary']) byId(id).textContent = '';
      for (const id of ['meetings-error','meeting-chat-error','meeting-create-error','meeting-minutes-error']) setError(id, null);
      for (const id of ['meeting-search','meeting-state-filter']) byId(id).value = '';
      byId('meeting-directory').hidden = false; byId('meeting-room').hidden = true;
      byId('meetings-empty').hidden = true; byId('meeting-create').disabled = true;
      byId('meetings-page').removeAttribute('aria-busy');
      byId('meeting-room').removeAttribute('aria-busy');
    },
    async load(quiet = false) {
      if (!state.user || (quiet && this.busy)) return;
      const ticket = this.checkpoint(), request = ++this.listRequest;
      if (!quiet) byId('meetings-page').setAttribute('aria-busy', 'true');
      try {
        const [data, projects] = await Promise.all([api('/api/meetings'), api('/api/projects')]);
        if (!this.current(ticket) || request !== this.listRequest) return;
        this.items = data.items ?? []; this.projects = projects;
        const select = byId('meeting-project-filter'), selected = select.value;
        select.replaceChildren(option('', 'Tất cả dự án'), ...projects.map(project => option(project.id, project.name)));
        select.value = projects.some(project => String(project.id) === selected) ? selected : '';
        byId('meeting-create').disabled = !projects.some(project => this.canCreate(project.id));
        setError('meetings-error', null);
        if (this.roomId) await this.refreshRoom(quiet); else this.renderDirectory();
      } catch (error) {
        if (error.stale || !this.current(ticket) || request !== this.listRequest) return;
        setError('meetings-error', error);
        byId('meetings-summary').textContent = 'Chưa tải được cuộc họp. Chọn Làm mới để thử lại.';
        byId('meetings-empty').hidden = true;
      } finally {
        if (this.current(ticket) && request === this.listRequest) byId('meetings-page').removeAttribute('aria-busy');
      }
    },
    canCreate(projectId) { return userHas(state.user, 'owner', projectId) || userHas(state.user, 'assigner', projectId); },
    renderDirectory() {
      const query = byId('meeting-search').value.trim().toLocaleLowerCase('vi');
      const project = byId('meeting-project-filter').value, status = byId('meeting-state-filter').value;
      const filtered = this.items.filter(meeting => (!project || String(meeting.project_id) === project) &&
        (!status || (status === 'concluded' ? meeting.status === 'concluded' : meeting.status !== 'concluded')) &&
        (!query || [meeting.title, meeting.agenda, meeting.project_name].join(' ').toLocaleLowerCase('vi').includes(query)));
      byId('meetings-summary').textContent = filtered.length + ' cuộc họp' + (this.items.length ? ' · ' + this.items.filter(item => item.status !== 'concluded').length + ' đang mở trong phạm vi của bạn' : ' trong phạm vi của bạn');
      byId('meeting-list').replaceChildren(...filtered.map(meeting => {
        const card = node('article', null, 'panel meeting-card'); card.dataset.meetingId = meeting.id;
        const mark = node('span', '☷', 'meeting-card-mark'); mark.setAttribute('aria-hidden', 'true');
        const content = node('div', null, 'meeting-card-content'), title = node('h2');
        title.append(button(meeting.title, () => this.open(meeting.id), 'text-button meeting-card-title'));
        const meta = node('p', null, 'meeting-card-meta');
        meta.append(node('span', meeting.project_name), node('span', 'Chủ trì: ' + (meeting.host_name || personName(meeting.host_id))));
        content.append(meta, title, node('p', meeting.agenda, 'meeting-card-agenda'));
        const foot = node('div', null, 'meeting-card-foot');
        const badge = node('span', roomStates[meeting.status] ?? meeting.status, 'meeting-state'); badge.dataset.state = meeting.status;
        foot.append(badge, node('span', (meeting.participant_count ?? 0) + ' DW · Vòng ' + (meeting.current_round ?? 0)), node('time', date(meeting.updated_at)));
        const join = button(meeting.status === 'concluded' ? 'Xem biên bản →' : 'Vào cuộc họp →', () => this.open(meeting.id), 'button meeting-card-open');
        content.append(foot); card.append(mark, content, join); return card;
      }));
      byId('meetings-empty').hidden = filtered.length > 0;
      byId('meetings-empty-title').textContent = this.items.length ? 'Chưa có cuộc họp phù hợp' : 'Một cuộc trao đổi, bước tiếp theo rõ ràng';
      byId('meetings-empty-copy').textContent = this.items.length ? 'Thử thay đổi nội dung tìm kiếm, dự án hoặc trạng thái.' : this.projects.length ? 'Tạo cuộc họp trong dự án và mời các DW đang được bổ nhiệm để bắt đầu.' : 'Bạn cần được phân công vào một dự án để tham gia cuộc họp.';
    },
    async open(id) {
      this.roomId = String(id); this.detail = null; this.roomRequest++;
      byId('meeting-directory').hidden = true; byId('meeting-room').hidden = false;
      byId('meeting-room-title').textContent = 'Đang mở cuộc họp…';
      for (const key of ['meeting-participants','meeting-transcript','meeting-minutes-preview']) byId(key).replaceChildren();
      for (const key of ['meeting-room-meta','meeting-room-project','meeting-room-agenda','meeting-round-status','meeting-round-count','meeting-room-state']) byId(key).textContent = '';
      byId('meeting-chat-form').reset(); setError('meeting-chat-error', null);
      for (const key of ['meeting-next-round','meeting-conclude','meeting-edit-minutes']) byId(key).hidden = true;
      byId('meeting-chat').disabled = true; byId('meeting-chat-send').disabled = true;
      await this.refreshRoom();
    },
    back() {
      this.roomId = null; this.detail = null; this.roomRequest++;
      byId('meeting-room').hidden = true; byId('meeting-directory').hidden = false;
      byId('meeting-chat-form').reset(); setError('meetings-error', null); this.renderDirectory();
      byId('meetings-title').setAttribute('tabindex', '-1'); byId('meetings-title').focus();
    },
    async refreshRoom(quiet = false) {
      if (!this.roomId || (quiet && this.busy)) return;
      const id = this.roomId, ticket = this.checkpoint(), request = ++this.roomRequest;
      if (!quiet) byId('meeting-room').setAttribute('aria-busy', 'true');
      try {
        const detail = await api(path(id));
        if (!this.current(ticket) || request !== this.roomRequest || id !== this.roomId) return;
        const changed = JSON.stringify(this.detail) !== JSON.stringify(detail);
        this.detail = detail;
        if (changed || !quiet) this.renderRoom();
        setError('meetings-error', null);
      } catch (error) {
        if (error.stale || !this.current(ticket) || request !== this.roomRequest || id !== this.roomId) return;
        if (error.status === 403 || error.status === 404) this.hideRestrictedRoom();
        setError('meetings-error', error);
        if (!this.detail) byId('meeting-room-title').textContent = 'Chưa mở được cuộc họp';
      } finally {
        if (this.current(ticket) && request === this.roomRequest) byId('meeting-room').removeAttribute('aria-busy');
      }
    },
    hideRestrictedRoom() {
      this.detail = null;
      for (const id of ['meeting-participants','meeting-transcript','meeting-minutes-preview']) byId(id).replaceChildren();
      for (const id of ['meeting-room-meta','meeting-room-project','meeting-room-agenda','meeting-round-status','meeting-round-count','meeting-room-state']) byId(id).textContent = '';
      for (const id of ['meeting-next-round','meeting-conclude','meeting-edit-minutes','meeting-chat-form','meeting-transcript-empty']) byId(id).hidden = true;
      byId('meeting-chat-form').reset(); this.closeMinutes();
    },
    renderRoom() {
      const {meeting, participants = [], messages = [], can_manage: manage, max_rounds: maximum = 3} = this.detail;
      const closed = meeting.status === 'concluded', running = meeting.status === 'round_running';
      byId('meeting-room-title').textContent = meeting.title;
      byId('meeting-room-project').textContent = meeting.project_name;
      byId('meeting-room-meta').textContent = 'Chủ trì: ' + (meeting.host_name || personName(meeting.host_id)) + ' · ' + date(meeting.created_at);
      byId('meeting-room-agenda').textContent = meeting.agenda;
      byId('meeting-room-state').textContent = roomStates[meeting.status] ?? meeting.status;
      byId('meeting-room-state').dataset.state = meeting.status;
      byId('meeting-round-count').textContent = 'Vòng ' + meeting.current_round + ' / ' + maximum;
      const next = byId('meeting-next-round'); next.hidden = !manage || closed;
      next.disabled = running || meeting.current_round >= maximum || this.busy;
      next.textContent = running ? 'Đang trao đổi…' : meeting.current_round ? 'Bắt đầu vòng tiếp theo' : 'Bắt đầu vòng trao đổi';
      for (const id of ['meeting-conclude','meeting-edit-minutes']) { byId(id).hidden = !manage || closed; byId(id).disabled = this.busy; }
      const thinking = participants.find(person => person.state === 'thinking');
      byId('meeting-round-status').textContent = closed ? 'Cuộc họp đã kết thúc. Biên bản và các việc đã xác nhận được lưu bên cạnh.' : running ? thinking ? (thinking.employee_name || thinking.worker_id) + ' đang chuẩn bị ý kiến. Các thành viên tiếp tục theo thứ tự.' : 'Vòng trao đổi đang trong hàng đợi. Ý kiến sẽ xuất hiện khi DW hoàn tất lượt.' : meeting.current_round >= maximum ? 'Đã đủ ' + maximum + ' vòng trao đổi. Chủ trì có thể rà soát và chốt biên bản.' : meeting.current_round ? 'Vòng trao đổi đã dừng. Thêm câu hỏi hoặc bắt đầu vòng tiếp theo.' : 'Gửi bối cảnh trước khi chủ trì bắt đầu vòng trao đổi đầu tiên.';
      byId('meeting-participants').replaceChildren(...participants.map(person => {
        const card = node('article', null, 'meeting-person'); card.dataset.state = person.state; card.dataset.worker = person.worker_id;
        const avatar = node('span', person.worker_id?.replace('DW-', ''), 'meeting-person-avatar'); avatar.setAttribute('aria-hidden', 'true');
        const content = node('div'); content.append(node('strong', person.employee_name || person.worker_id), node('span', person.role_name || person.worker_id));
        const status = node('p', participantStates[person.state] ?? person.state, 'meeting-person-status'); status.dataset.state = person.state;
        card.append(avatar, content, status);
        if (person.error) {
          const reason = node('details', null, 'meeting-participant-error');
          reason.append(node('summary', 'Xem lý do'), node('p', person.error)); card.append(reason);
        }
        return card;
      }));
      const list = byId('meeting-transcript'), shouldFollow = list.scrollHeight - list.scrollTop - list.clientHeight < 100;
      const previousCount = list.children.length;
      list.replaceChildren(...messages.map(message => this.message(message)));
      if (shouldFollow) list.scrollTop = list.scrollHeight;
      if (messages.length > previousCount) byId('meeting-new-message').textContent = messages.length + ' lời nhắn trong cuộc họp.';
      byId('meeting-transcript-empty').hidden = messages.length > 0;
      byId('meeting-chat').disabled = closed || this.busy; byId('meeting-chat-send').disabled = closed || this.busy;
      byId('meeting-chat-form').hidden = closed;
      this.renderOutcome();
    },
    message(message) {
      const item = node('li', null, 'meeting-message'); item.dataset.kind = message.kind; item.dataset.messageId = message.id;
      const heading = node('div', null, 'meeting-message-heading');
      const author = node('strong', message.author_name || message.worker_id || personName(message.author_id));
      const kind = node('span', message.kind === 'dw' ? message.worker_id || 'DW' : message.kind === 'human' ? 'Thành viên' : 'Hệ thống', 'meeting-author-kind');
      const time = node('time', date(message.created_at)); time.dateTime = message.created_at ?? '';
      heading.append(author, kind, time);
      if (message.round_number) heading.append(node('span', 'Vòng ' + message.round_number, 'meeting-message-round'));
      item.append(heading, node('div', message.text, 'meeting-message-text'));
      if (Array.isArray(message.evidence) && message.evidence.length) {
        const evidence = node('details', null, 'meeting-evidence'), list = node('ul');
        evidence.append(node('summary', 'Bằng chứng & tham chiếu (' + message.evidence.length + ')'));
        for (const entry of message.evidence) list.append(node('li', typeof entry === 'string' ? entry : JSON.stringify(entry)));
        evidence.append(list); item.append(evidence);
      }
      return item;
    },
    renderOutcome() {
      const {meeting, actions = []} = this.detail, target = byId('meeting-minutes-preview'); target.replaceChildren();
      const final = meeting.status === 'concluded';
      target.append(node('span', final ? 'Đã được chủ trì xác nhận' : 'Bản nháp · Chưa chốt', 'meeting-outcome-state'));
      if (meeting.minutes) target.append(node('p', meeting.minutes, 'meeting-preserve meeting-minutes-copy'));
      else target.append(node('p', 'Chủ trì sẽ ghi lại nội dung đã thống nhất, quyết định và người theo dõi sau cuộc họp.', 'meeting-outcome-empty'));
      if (meeting.decisions?.length) {
        const list = node('ul', null, 'meeting-decisions');
        for (const decision of meeting.decisions) list.append(node('li', decision));
        target.append(node('h3', final ? 'Quyết định đã xác nhận' : 'Quyết định dự thảo'), list);
      }
      if (actions.length) {
        const list = node('ul', null, 'meeting-accepted-actions');
        for (const action of actions) {
          const row = node('li');
          row.append(node('strong', action.title), node('span', (action.assignee_name || action.assignee_id) + ' · Hạn ' + action.deadline));
          if (action.job_id) row.append(button('Xem công việc →', () => openJob(action.job_id), 'text-button'));
          else row.append(node('small', 'Người nhận theo dõi và hoàn thành.'));
          list.append(row);
        }
        target.append(node('h3', 'Việc đã xác nhận'), list);
      }
    },
    async mutate(suffix, method, values) {
      if (!this.detail || this.busy) return null;
      const id = this.roomId, ticket = this.checkpoint();
      this.busy = true; this.roomRequest++; byId('meeting-room').setAttribute('aria-busy', 'true'); this.renderRoom();
      try {
        const detail = await api(path(id) + suffix, method, values);
        if (!this.current(ticket) || this.roomId !== id) return null;
        // A manually triggered read may have begun while this mutation was pending.
        this.roomRequest++; byId('meeting-room').removeAttribute('aria-busy');
        this.detail = detail;
        const index = this.items.findIndex(item => String(item.id) === id);
        if (index >= 0) this.items[index] = {...this.items[index], ...detail.meeting};
        return detail;
      } catch (error) {
        if (error.stale || !this.current(ticket) || this.roomId !== id) return null;
        if (error.status === 403 || error.status === 404) {
          // Losing management rights does not necessarily remove read access.
          await this.refreshRoom();
          if (!this.current(ticket) || this.roomId !== id) return null;
        }
        throw error;
      } finally {
        if (this.current(ticket)) {
          this.busy = false;
          if (this.roomId === id) byId('meeting-room').removeAttribute('aria-busy');
          if (this.detail) this.renderRoom();
        }
      }
    },
    async sendMessage() {
      const text = byId('meeting-chat').value.trim(); if (!text || this.busy) return;
      const ticket = this.checkpoint(), id = this.roomId; setError('meeting-chat-error', null);
      try {
        if (await this.mutate('/messages', 'POST', {text})) {
          byId('meeting-chat').value = ''; byId('meeting-chat').focus();
          byId('meeting-transcript').scrollTop = byId('meeting-transcript').scrollHeight;
        }
      } catch (error) { if (this.current(ticket) && id === this.roomId) setError('meeting-chat-error', error); }
    },
    async startRound() {
      setError('meetings-error', null);
      try { await this.mutate('/rounds', 'POST', {}); }
      catch (error) { setError('meetings-error', error); }
    },
    async openCreate() {
      if (this.creating) return;
      const ticket = this.checkpoint(), request = ++this.createRequest;
      if (!this.projects.length) await this.load();
      if (!this.current(ticket) || request !== this.createRequest) return;
      const allowed = this.projects.filter(project => this.canCreate(project.id)); if (!allowed.length) return;
      byId('meeting-create-form').reset(); setError('meeting-create-error', null);
      const preferred = byId('meeting-project-filter').value;
      byId('meeting-create-project').replaceChildren(...allowed.map(project => option(project.id, project.name)));
      if (allowed.some(project => String(project.id) === preferred)) byId('meeting-create-project').value = preferred;
      byId('meeting-create-dialog').showModal();
      await this.loadInvitees();
      if (this.current(ticket) && byId('meeting-create-dialog').open) byId('meeting-create-topic').focus();
    },
    async loadInvitees() {
      const ticket = this.checkpoint(), request = ++this.createRequest, projectId = byId('meeting-create-project').value;
      this.workers = []; byId('meeting-create-submit').disabled = true;
      byId('meeting-selection-count').textContent = '0 đã chọn';
      byId('meeting-create-participants').replaceChildren(node('p', 'Đang đọc bổ nhiệm trong dự án…', 'muted'));
      setError('meeting-create-error', null);
      try {
        const workers = await api('/api/projects/' + encodeURIComponent(projectId) + '/workers');
        if (!this.current(ticket) || request !== this.createRequest || projectId !== byId('meeting-create-project').value || !byId('meeting-create-dialog').open) return;
        this.workers = workers.filter(worker => worker.state === 'active');
        byId('meeting-create-participants').replaceChildren(...this.workers.map(worker => {
          const label = node('label', null, 'selection-option meeting-invite-option'), input = node('input');
          input.type = 'checkbox'; input.name = 'participant_ids'; input.value = worker.id;
          const content = node('span'); content.append(node('strong', worker.employee_name || worker.id), node('small', worker.id + ' · ' + (worker.name || worker.description || '')));
          label.append(input, content); input.addEventListener('change', () => this.updateInviteSelection()); return label;
        }));
        if (!this.workers.length) byId('meeting-create-participants').append(node('p', 'Chưa có DW đang hoạt động. Bổ nhiệm hoặc tiếp tục DW trong dự án trước khi tạo cuộc họp.', 'muted'));
      } catch (error) { if (!error.stale && this.current(ticket) && request === this.createRequest) setError('meeting-create-error', error); }
    },
    updateInviteSelection() {
      const count = byId('meeting-create-participants').querySelectorAll('input:checked').length;
      byId('meeting-selection-count').textContent = count + ' đã chọn'; byId('meeting-create-submit').disabled = !count || this.creating;
    },
    closeCreate() { this.createRequest++; byId('meeting-create-dialog').close(); },
    async create() {
      if (this.creating) return;
      const form = byId('meeting-create-form'); if (!form.reportValidity()) return;
      const data = new FormData(form), ids = data.getAll('participant_ids'); if (!ids.length) return;
      const projectId = data.get('project_id'), ticket = this.checkpoint(), request = ++this.createRequest;
      const submission = ++this.createSubmission; this.creating = true;
      for (const input of form.querySelectorAll('input,select,textarea')) input.disabled = true;
      const control = byId('meeting-create-submit'); control.disabled = true; setError('meeting-create-error', null);
      try {
        const detail = await api('/api/projects/' + encodeURIComponent(projectId) + '/meetings', 'POST', {title: data.get('title').trim(), agenda: data.get('agenda').trim(), participant_ids: ids});
        if (!this.current(ticket) || request !== this.createRequest || !byId('meeting-create-dialog').open) return;
        this.closeCreate(); await this.open(detail.meeting.id); await this.load(true);
      } catch (error) {
        if (!error.stale && this.current(ticket) && request === this.createRequest) setError('meeting-create-error', error);
      } finally {
        if (this.current(ticket) && submission === this.createSubmission) {
          this.creating = false;
          for (const input of form.querySelectorAll('input,select,textarea')) input.disabled = false;
          this.updateInviteSelection();
        }
      }
    },
    async openMinutes() {
      if (!this.detail?.can_manage || this.detail.meeting.status === 'concluded' || this.busy) return;
      const ticket = this.checkpoint(), id = this.roomId, request = ++this.minutesRequest, {meeting} = this.detail;
      byId('meeting-minutes-form').reset(); setError('meeting-minutes-error', null);
      byId('meeting-minutes-text').value = meeting.minutes || '';
      byId('meeting-decisions-text').value = (meeting.decisions || []).join('\n');
      byId('meeting-action-rows').replaceChildren(); byId('meeting-actions-empty').hidden = false;
      byId('meeting-minutes-note').textContent = meeting.status === 'round_running' ? 'Kết thúc cuộc họp sẽ dừng những lượt DW chưa hoàn tất. Rà soát lời nhắn đã có trước khi xác nhận.' : 'Ghi lại điều đã thống nhất. Bản nháp có thể lưu để tiếp tục trao đổi; xác nhận sẽ kết thúc cuộc họp.';
      this.actionWorkers = []; byId('meeting-action-add').disabled = true;
      byId('meeting-minutes-dialog').showModal();
      try {
        const workers = await api('/api/projects/' + encodeURIComponent(meeting.project_id) + '/workers');
        if (!this.current(ticket) || id !== this.roomId || request !== this.minutesRequest || !byId('meeting-minutes-dialog').open) return;
        this.actionWorkers = workers.filter(worker => worker.state === 'active');
        byId('meeting-action-add').disabled = false;
      } catch (error) { if (!error.stale && this.current(ticket) && id === this.roomId && request === this.minutesRequest) setError('meeting-minutes-error', error); }
    },
    closeMinutes() { this.minutesRequest++; byId('meeting-minutes-dialog').close(); },
    addAction() {
      if (!this.detail || byId('meeting-action-rows').children.length >= 30) return;
      const index = ++this.actionSequence, row = node('div', null, 'meeting-action-row'); row.dataset.action = String(index);
      const heading = node('div', null, 'section-heading');
      heading.append(node('h4', 'Việc cần làm'), button('Xóa', () => { row.remove(); byId('meeting-actions-empty').hidden = byId('meeting-action-rows').children.length > 0; byId('meeting-conclusion-confirm').checked = false; byId('meeting-action-add').disabled = false; }, 'text-button'));
      const title = node('input'); title.name = 'action_title'; title.required = true; title.maxLength = 200; title.placeholder = 'Kết quả cụ thể cần hoàn thành';
      const kind = node('select'); kind.name = 'assignee_kind';
      const digital = option('dw', 'Nhân viên số'); digital.disabled = !this.canCreate(this.detail.meeting.project_id);
      kind.append(option('human', 'Đồng nghiệp'), digital);
      const assignee = node('select'); assignee.name = 'assignee_id'; assignee.required = true;
      const deadline = node('input'); deadline.name = 'deadline'; deadline.type = 'date'; deadline.required = true;
      const fields = node('div', null, 'meeting-action-fields'); fields.append(labeled('Giao cho', kind), labeled('Người nhận', assignee), labeled('Hạn hoàn thành', deadline));
      const confirm = node('label', null, 'check-field meeting-action-confirm'), checkbox = node('input'); checkbox.type = 'checkbox'; checkbox.name = 'action_confirmed';
      confirm.append(checkbox, node('span', 'Tôi xác nhận giao việc này cho người nhận đã chọn.'));
      const resetConfirmation = () => { checkbox.checked = false; };
      const populate = () => {
        const choices = kind.value === 'dw' ? this.actionWorkers.map(worker => [worker.id, (worker.employee_name || worker.id) + ' · ' + worker.id]) : state.users.filter(user => scoped(user, this.detail.meeting.project_id)).map(user => [user.id, user.name]);
        assignee.replaceChildren(option('', choices.length ? 'Chọn người nhận' : 'Chưa có người nhận phù hợp'), ...choices.map(([id, name]) => option(id, name)));
        resetConfirmation();
      };
      kind.addEventListener('change', populate);
      for (const control of [title, assignee, deadline]) control.addEventListener('input', resetConfirmation);
      populate(); row.append(heading, labeled('Nội dung công việc', title), fields, confirm);
      byId('meeting-action-rows').append(row); byId('meeting-actions-empty').hidden = true; byId('meeting-conclusion-confirm').checked = false;
      byId('meeting-action-add').disabled = byId('meeting-action-rows').children.length >= 30; title.focus();
    },
    minuteValues() {
      const decisions = lines(byId('meeting-decisions-text').value);
      if (decisions.length > 50 || decisions.some(decision => decision.length > 200)) throw new Error('Mỗi quyết định tối đa 200 ký tự, tối đa 50 quyết định.');
      return {minutes: byId('meeting-minutes-text').value.trim(), decisions};
    },
    async saveMinutes() {
      if (!this.detail || this.busy) return;
      const ticket = this.checkpoint(), id = this.roomId; setError('meeting-minutes-error', null);
      const control = byId('meeting-minutes-save'); control.disabled = true;
      try {
        if (await this.mutate('/minutes', 'PUT', this.minuteValues())) {
          byId('meeting-minutes-note').textContent = 'Đã lưu biên bản và quyết định dưới dạng bản nháp. Các việc trong biểu mẫu chỉ được giao khi xác nhận kết thúc.';
        }
      } catch (error) { if (this.current(ticket) && id === this.roomId) setError('meeting-minutes-error', error); }
      finally { if (this.current(ticket)) control.disabled = false; }
    },
    async conclude() {
      if (!this.detail || this.busy) return;
      const form = byId('meeting-minutes-form'); if (!form.reportValidity()) return;
      setError('meeting-minutes-error', null);
      if (!byId('meeting-conclusion-confirm').checked) { setError('meeting-minutes-error', new Error('Xác nhận bạn đã rà soát biên bản trước khi kết thúc.')); byId('meeting-conclusion-confirm').focus(); return; }
      const actions = [];
      for (const row of byId('meeting-action-rows').children) {
        const checked = row.querySelector('[name="action_confirmed"]');
        if (!checked.checked) { setError('meeting-minutes-error', new Error('Xác nhận từng việc được giao hoặc xóa việc chưa thống nhất.')); checked.focus(); return; }
        actions.push({title: row.querySelector('[name="action_title"]').value.trim(), body: '', assignee_kind: row.querySelector('[name="assignee_kind"]').value, assignee_id: row.querySelector('[name="assignee_id"]').value, deadline: row.querySelector('[name="deadline"]').value});
      }
      const ticket = this.checkpoint(), id = this.roomId, control = byId('meeting-minutes-submit'); control.disabled = true;
      try { if (await this.mutate('/conclude', 'POST', {...this.minuteValues(), actions})) this.closeMinutes(); }
      catch (error) { if (this.current(ticket) && id === this.roomId) setError('meeting-minutes-error', error); }
      finally { if (this.current(ticket)) control.disabled = false; }
    },
  };
  window.DWMeetings = ui;
  bindAction('meetings-refresh', () => ui.load(), true);
  bindAction('meeting-create', () => ui.openCreate());
  bindAction('meeting-back', () => ui.back());
  bindAction('meeting-next-round', () => ui.startRound());
  bindAction('meeting-conclude', () => ui.openMinutes());
  bindAction('meeting-edit-minutes', () => ui.openMinutes());
  bindAction('meeting-action-add', () => ui.addAction());
  bindAction('meeting-minutes-save', () => ui.saveMinutes());
  for (const id of ['meeting-create-close','meeting-create-cancel']) bindAction(id, () => ui.closeCreate());
  for (const id of ['meeting-minutes-close','meeting-minutes-cancel']) bindAction(id, () => ui.closeMinutes());
  for (const id of ['meeting-create-dialog','meeting-minutes-dialog']) byId(id).addEventListener('cancel', () => { if (id === 'meeting-create-dialog') ui.createRequest++; else ui.minutesRequest++; });
  for (const id of ['meeting-search','meeting-project-filter','meeting-state-filter']) byId(id).addEventListener(id === 'meeting-search' ? 'input' : 'change', () => ui.renderDirectory());
  byId('meeting-create-project').addEventListener('change', () => void ui.loadInvitees());
  byId('meeting-chat-form').addEventListener('submit', event => { event.preventDefault(); void ui.sendMessage(); });
  byId('meeting-create-form').addEventListener('submit', event => { event.preventDefault(); void ui.create(); });
  byId('meeting-minutes-form').addEventListener('submit', event => { event.preventDefault(); void ui.conclude(); });
  byId('meeting-chat').addEventListener('keydown', event => { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); byId('meeting-chat-form').requestSubmit(); } });
  for (const id of ['meeting-minutes-text','meeting-decisions-text','meeting-action-rows']) byId(id).addEventListener('input', () => { byId('meeting-conclusion-confirm').checked = false; });
})();
