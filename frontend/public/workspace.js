/* Fluent workspace views and account/assignment flows. No external dependencies. */
(() => {
  const ui = {
    portfolio: null, portfolioRequest: 0, inboxFilter: 'all', detailViews: new Map(), batchEpoch: 0,
    reset() {
      this.portfolioRequest++; this.batchEpoch++; this.portfolio = null; this.inboxFilter = 'all'; this.detailViews.clear();
      for (const id of ['password-dialog','batch-dialog']) byId(id).close();
      for (const id of ['password-form','batch-form']) byId(id).reset();
      for (const id of ['batch-projects','batch-workers','batch-roles','batch-review','portfolio-grid','portfolio-stats','team-stats','handoff-stats']) byId(id).replaceChildren();
      for (const id of ['password-error','batch-error','portfolio-error','editor-error']) { byId(id).hidden = true; byId(id).textContent = ''; }
      for (const id of ['team-search','handoff-search','inbox-search','team-state-filter']) byId(id).value = '';
      byId('handoff-view-filter').value = 'open';
      for (const control of byId('inbox-filters').querySelectorAll('button')) control.setAttribute('aria-pressed',String(control.dataset.filter === 'all'));
      for (const id of ['team-assign','projects-assign','project-assign','account-password']) byId(id).hidden = true;
      this.selectProjectSection('overview');
    },
    updatePermissions() {
      const owner = !!state.user?.roles?.includes('owner');
      byId('account-password').hidden = !state.user;
      for (const id of ['team-assign','projects-assign']) byId(id).hidden = !owner;
      byId('project-assign').hidden = !state.project || !userHas(state.user,'owner',state.project.id);
    },
    renderStats(id, values) {
      byId(id).replaceChildren(...values.map(([label,value,description]) => {
        const card = node('div',null,'screen-stat');
        card.append(node('span',label),node('strong',value ?? '—'),node('small',description)); return card;
      }));
    },
    async loadPortfolio() {
      const request = ++this.portfolioRequest, viewer = state.user;
      try {
        const data = await api('/api/portfolio');
        if (request !== this.portfolioRequest || viewer !== state.user) return;
        this.portfolio = data; this.renderPortfolio(); byId('portfolio-error').hidden = true;
      } catch (error) {
        if (error.stale || request !== this.portfolioRequest || viewer !== state.user) return;
        byId('portfolio-error').textContent = 'Chưa tải được tổng quan danh mục. ' + error.message;
        byId('portfolio-error').hidden = false;
      }
    },
    renderPortfolio() {
      const {projects = [], totals = {}} = this.portfolio ?? {};
      this.renderStats('portfolio-stats', [
        ['Dự án', totals.projects, 'Trong phạm vi tài khoản'],
        ['DW đang hoạt động',totals.active_workers,'Nhân viên số có bổ nhiệm hoạt động'],
        ['Công việc đang mở',totals.open_jobs,'Tiếp tục theo hàng đợi của từng dự án'],
        ['Hồ sơ đã xác minh',totals.verified_cases,'Kết quả được người phụ trách xác nhận'],
      ]);
      byId('portfolio-grid').replaceChildren(...projects.map(project => {
        const card = node('article',null,'panel portfolio-card'); card.dataset.projectId = project.id;
        const heading = node('div',null,'portfolio-card-heading');
        const mark = node('span','⌑','project-folder'); mark.setAttribute('aria-hidden','true');
        const title = node('h2'); const control = button(project.name,()=>this.openProject(project.id),'text-button'); control.dataset.projectId = project.id;
        title.append(control); heading.append(mark,title);
        const metrics = project.metrics ?? {};
        card.append(heading,node('p',project.repo || 'Chưa kết nối kho GitHub','portfolio-repo'));
        const stats = node('div',null,'portfolio-card-stats');
        stats.append(node('span',metrics.active_workers + ' DW hoạt động'),node('span',metrics.open_jobs + ' việc đang mở'));
        const status = node('p',project.last_error ? 'Cần kiểm tra kết nối' : project.auto_sync && project.repo ? 'Theo dõi nguồn công việc' : project.repo ? 'Theo dõi tự động đang tắt' : 'Sẵn sàng thiết lập','portfolio-monitor');
        status.dataset.state = project.last_error ? 'error' : project.auto_sync && project.repo ? 'active' : 'waiting';
        card.append(stats,status); return card;
      }));
      this.markProject(state.project?.id);
    },
    markProject(id) {
      for (const card of byId('portfolio-grid').children) {
        const selected = String(card.dataset.projectId) === String(id); card.dataset.selected = String(selected);
        const control = card.querySelector('button'); if (selected) control.setAttribute('aria-current','true'); else control.removeAttribute('aria-current');
      }
      this.updatePermissions();
    },
    async openProject(id) {
      const project = state.projects.find(p => String(p.id) === String(id)); if (!project) return;
      byId('project-select').value = project.id; byId('worker-filter').value = ''; byId('status-filter').value = '';
      this.selectProjectSection('overview'); await loadProject(project);
    },
    selectProjectSection(name, focus = false) {
      for (const control of byId('project-subtabs').querySelectorAll('button')) {
        const selected = control.dataset.section === name;
        control.setAttribute('aria-selected',String(selected)); control.tabIndex = selected ? 0 : -1;
        byId(control.dataset.section).hidden = !selected; if (selected && focus) control.focus();
      }
    },
    detailTabs(key, entries) {
      const root = node('div',null,'detail-tabs'), tabs = node('div',null,'detail-tablist'); tabs.setAttribute('role','tablist'); tabs.setAttribute('aria-label','Nội dung chi tiết');
      const selected = Math.min(this.detailViews.get(key) ?? 0,entries.length - 1);
      const panels = entries.map(([title,content],index) => {
        const control = node('button',title); control.type='button';control.id=key+'-detail-tab-'+index;control.setAttribute('role','tab');control.setAttribute('aria-controls',key+'-detail-panel-'+index);
        const panel=node('section',null,'detail-tab-panel'); panel.id=key+'-detail-panel-'+index;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',control.id);panel.tabIndex=0;panel.append(content);
        control.addEventListener('click',()=>select(index));
        control.addEventListener('keydown',event=>{const offsets={ArrowRight:1,ArrowLeft:-1,Home:-index,End:entries.length-1-index};if(Object.hasOwn(offsets,event.key)){event.preventDefault();const next=(index+offsets[event.key]+entries.length)%entries.length;select(next);tabs.children[next].focus();}});
        tabs.append(control); return panel;
      });
      const select = index => {
        this.detailViews.set(key,index);
        [...tabs.children].forEach((control,i)=>{control.setAttribute('aria-selected',String(i===index));control.tabIndex=i===index?0:-1;panels[i].hidden=i!==index;});
      };
      root.append(tabs,...panels); select(selected); return root;
    },
    async openBatch(projectIds = [], workerIds = []) {
      const epoch = ++this.batchEpoch, viewer = state.user;
      if (!viewer?.roles.includes('owner')) return;
      await Promise.all([loadEmployees(),loadProjectsForAssignment()]);
      if (viewer !== state.user || epoch !== this.batchEpoch) return;
      byId('batch-form').reset(); byId('batch-error').hidden = true;
      const allowed = state.projects.filter(p=>userHas(viewer,'owner',p.id));
      const projects = byId('batch-projects'), workers = byId('batch-workers');
      projects.replaceChildren(...allowed.map(project => this.selection('project_ids',project.id,project.name,project.repo || 'Kho GitHub chưa được cấu hình',projectIds.some(id=>String(id)===String(project.id)))));
      workers.replaceChildren(...state.employees.slice(0,7).map(employee => this.selection('worker_ids',employee.id,employee.name,employee.job_title,workerIds.includes(employee.id))));
      if (!allowed.length) projects.append(node('p','Chưa có dự án bạn có quyền bổ nhiệm. Tạo dự án hoặc liên hệ chủ sở hữu.','muted'));
      this.updateBatchRoles(); byId('batch-dialog').showModal();
    },
    selection(name,value,title,subtitle,checked) {
      const label=node('label',null,'selection-option'), input=node('input');input.type='checkbox';input.name=name;input.value=value;input.checked=checked;
      const content=node('span');content.append(node('strong',title),node('small',subtitle));label.append(input,content);
      input.addEventListener('change',()=>this.updateBatchRoles());return label;
    },
    batchSelection() {
      const form=byId('batch-form'); return {
        projectIds:[...form.querySelectorAll('[name="project_ids"]:checked')].map(c=>c.value),
        workerIds:[...form.querySelectorAll('[name="worker_ids"]:checked')].map(c=>c.value),
      };
    },
    updateBatchRoles() {
      const {projectIds,workerIds}=this.batchSelection();
      const previous = new FormData(byId('batch-form'));
      const fields=appointments.map(([name,label,role])=>{
        const eligible=state.users.filter(user=>projectIds.length && projectIds.every(id=>userHas(user,role,id)));
        return field(label,name,{required:true,value:previous.get(name),choices:eligible.map(user=>[user.id,user.name]),hint:!projectIds.length?'Chọn dự án để xem người phù hợp.':!eligible.length?'Chưa có người đủ vai trò trong tất cả dự án đã chọn.':''});
      });
      fields.push(field('SLA (giờ)','sla_hours',{type:'number',required:true,min:.1,max:168,step:'any',value:previous.get('sla_hours') || 4}));
      byId('batch-roles').replaceChildren(...fields);
      byId('batch-project-count').textContent=projectIds.length+' / 20';byId('batch-worker-count').textContent=workerIds.length+' / 7';
      const targets=projectIds.length*workerIds.length;
      const review=byId('batch-review'); review.replaceChildren(node('h3',targets ? 'Kiểm tra trước khi bổ nhiệm' : 'Chọn dự án và nhân viên số'));
      if (targets) {
        review.append(node('p',projectIds.length+' dự án × '+workerIds.length+' DW = '+targets+' lượt bổ nhiệm.','batch-target-count'));
        const projects=projectIds.map(id=>state.projects.find(p=>String(p.id)===id)?.name ?? id).join(', ');
        review.append(node('p','Dự án: '+projects),node('p','Nhân viên số: '+workerIds.join(', ')));
        review.append(node('p','Các lượt giống hệt sẽ được giữ nguyên. Thay đổi bổ nhiệm hiện có sẽ kích hoạt phiên bản mới và thay thế công việc theo bổ nhiệm cũ. Toàn bộ lựa chọn được lưu cùng một lần.','muted field-hint'));
      } else review.append(node('p','Tối đa 20 dự án và 7 nhân viên số cho mỗi lần bổ nhiệm.','muted'));
      const limit=projectIds.length>20 || workerIds.length>7;
      byId('batch-submit').disabled=!targets || limit;
      for(const c of byId('batch-projects').querySelectorAll('input')) c.disabled=projectIds.length>=20 && !c.checked;
      for(const c of byId('batch-workers').querySelectorAll('input')) c.disabled=workerIds.length>=7 && !c.checked;
    },
  };
  async function loadProjectsForAssignment() { const viewer=state.user;const projects=await api('/api/projects');if(viewer===state.user)state.projects=projects; }
  window.DWWorkspace=ui;
  byId('editor-form').addEventListener('invalid',event=>{for(let parent=event.target.parentElement;parent && parent!==event.currentTarget;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;},true);
  bindAction('team-assign',()=>ui.openBatch());
  bindAction('projects-assign',()=>ui.openBatch(state.project?[state.project.id]:[]));
  bindAction('project-assign',()=>ui.openBatch(state.project?[state.project.id]:[]));
  bindAction('refresh-inbox',loadInbox,true);
  byId('team-search').addEventListener('input',renderTeamDirectory);byId('team-state-filter').addEventListener('change',renderTeamDirectory);
  byId('handoff-search').addEventListener('input',renderHandoffs);byId('inbox-search').addEventListener('input',renderInbox);
  for(const control of byId('inbox-filters').querySelectorAll('button')) control.addEventListener('click',()=>{
    ui.inboxFilter=control.dataset.filter;for(const other of byId('inbox-filters').children)other.setAttribute('aria-pressed',String(other===control));renderInbox();
  });
  for(const control of byId('project-subtabs').querySelectorAll('button')) {
    control.addEventListener('click',()=>ui.selectProjectSection(control.dataset.section));
    control.addEventListener('keydown',event=>{const controls=[...byId('project-subtabs').children],index=controls.indexOf(control);const offsets={ArrowRight:1,ArrowLeft:-1,Home:-index,End:controls.length-1-index};if(Object.hasOwn(offsets,event.key)){event.preventDefault();ui.selectProjectSection(controls[(index+offsets[event.key]+controls.length)%controls.length].dataset.section,true);}});
  }
  bindAction('account-password',()=>{byId('password-form').reset();byId('password-error').hidden=true;byId('password-dialog').showModal();});
  bindAction('password-cancel',()=>byId('password-dialog').close());
  byId('password-dialog').addEventListener('close',()=>byId('password-form').reset());
  byId('password-dialog').addEventListener('cancel',event=>{if(byId('password-submit').disabled)event.preventDefault();});
  byId('password-form').addEventListener('submit',event=>{
    event.preventDefault();const submit=byId('password-submit');if(submit.disabled)return;
    const error=byId('password-error');error.hidden=true;
    const data=new FormData(event.target);
    if(data.get('new_password')!==data.get('confirm_password')) {error.textContent='Mật khẩu nhập lại chưa khớp.';error.hidden=false;byId('confirm-password').focus();return;}
    void whileBusy(submit,async()=>{
      const dialog=byId('password-dialog'),cancel=byId('password-cancel'),close=dialog.querySelector('.close');cancel.disabled=true;close.disabled=true;submit.textContent='Đang lưu…';
      const ticket=beginSessionChange();
      try {const result=await api('/api/account/password','POST',{current_password:data.get('current_password'),new_password:data.get('new_password')});if(!endSessionChange(ticket))return;state.user=result.user;ui.updatePermissions();dialog.close();notify('Đã đổi mật khẩu. Các phiên đăng nhập cũ đã kết thúc.');}
      catch(failure){if(!failure.stale){error.textContent=failure.status===422||failure.status===403?'Không thể đổi mật khẩu. Kiểm tra mật khẩu hiện tại và yêu cầu mật khẩu mới.':failure.message;error.hidden=false;}}
      finally{endSessionChange(ticket);cancel.disabled=false;close.disabled=false;submit.textContent='Lưu mật khẩu';}
    });
  });
  bindAction('batch-cancel',()=>byId('batch-dialog').close());
  byId('batch-dialog').addEventListener('cancel',event=>{if(byId('batch-submit').disabled && byId('batch-form').getAttribute('aria-busy')==='true')event.preventDefault();});
  byId('batch-form').addEventListener('submit',event=>{
    event.preventDefault();const submit=byId('batch-submit');if(submit.disabled)return;
    const {projectIds,workerIds}=ui.batchSelection();if(!projectIds.length||!workerIds.length||projectIds.length>20||workerIds.length>7)return;
    const data=new FormData(event.target),appointment=Object.fromEntries(appointments.map(([name])=>[name,state.users.find(user=>String(user.id)===data.get(name))?.id ?? data.get(name)]));appointment.sla_hours=Number(data.get('sla_hours'));
    const payload={project_ids:projectIds.map(id=>state.projects.find(p=>String(p.id)===id)?.id ?? id),worker_ids:workerIds,appointment};
    const dialog=byId('batch-dialog'),error=byId('batch-error');error.hidden=true;
    void whileBusy(submit,async()=>{
      const cancel=byId('batch-cancel'),close=dialog.querySelector('.close');cancel.disabled=true;close.disabled=true;submit.textContent='Đang bổ nhiệm…';byId('batch-form').setAttribute('aria-busy','true');
      const fields=[...byId('batch-form').querySelectorAll('input,select')];const disabled=fields.map(c=>c.disabled);fields.forEach(c=>c.disabled=true);
      try {
        const result=await api('/api/assignments/bulk','POST',payload);dialog.close();
        await Promise.all([loadEmployees(),state.page==='projects'?loadProjects(state.project?.id):ui.loadPortfolio()]);
        if(state.page==='dashboard')await window.DWDashboard?.load();
        notify('Đã bổ nhiệm '+result.workers+' DW vào '+result.projects+' dự án · '+result.created+' mới, '+result.updated+' cập nhật, '+result.unchanged+' giữ nguyên.');
      } catch(failure){if(!failure.stale){error.textContent=failure.message;error.hidden=false;}}
      finally{cancel.disabled=false;close.disabled=false;fields.forEach((c,i)=>c.disabled=disabled[i]);submit.textContent='Xác nhận bổ nhiệm';byId('batch-form').removeAttribute('aria-busy');}
    });
  });
})();
