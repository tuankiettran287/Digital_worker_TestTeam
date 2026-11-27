/* Real operational data. This view never creates sample work or sends mail. */
(() => {
  const roles = {
    'DW-P01': ['Theo dõi cam kết', 'P'], 'DW-M01': ['Chiến lược test', 'M'],
    'DW-L01': ['Điều phối & review', 'L'], 'DW-T01': ['Thiết kế test', 'T'],
    'DW-T02': ['Chuẩn hóa bug', 'B'], 'DW-A01': ['Script & pull request', 'A'],
    'DW-A02': ['Phân tích lỗi', 'F'],
  };
  const roleOrder = ['DW-M01','DW-L01','DW-T01','DW-A01','DW-A02','DW-T02','DW-P01'];
  const caseStates = {open:'Mới tiếp nhận',working:'Đang xử lý',waiting_human:'Chờ phản hồi',blocked:'Cần tháo gỡ',awaiting_verification:'Chờ xác minh',verified:'Đã xác minh',superseded:'Nguồn đã thay đổi'};
  const activityLabels = {...auditLabels,project_created:'Đã tạo dự án',project_updated:'Đã cập nhật phân công dự án',
    case_attention:'Hồ sơ cần phản hồi',case_ready_for_verification:'Hồ sơ sẵn sàng xác minh',case_verified:'Đã xác minh hồ sơ',
    automation_analysis_accepted:'A01 đã nhận phân tích A02',automation_analysis_resumed:'Tiếp tục sửa automation',automation_feedback_received:'Đã nhận phản hồi sửa automation',
    github_pr_merged:'PR đã được merge',github_pr_approved:'PR đã được chấp thuận',github_pr_closed:'PR đã đóng'};
  const symbols = {
    robot:'M7 8h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3ZM12 4v4M10 4h4M1 12v4M23 12v4M8 13h.01M16 13h.01M9 17h6',
    work:'M8 6V4h8v2M3 7h18v13H3ZM3 12a24 24 0 0 0 18 0M10 13h4',
    waiting:'M12 3a9 9 0 1 0 9 9M12 7v5l3 2M18 3v5M15.5 5.5h5',
    check:'M20 11v7a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3h8M8 11l4 4L21 5',
    team:'M15 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M9 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM17 4a3 3 0 0 1 0 6M17 14a4 4 0 0 1 4 4v2',
    inbox:'M4 5h16l2 13H2L4 5ZM3 13h5l2 3h4l2-3h5',
    folder:'M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v11H3ZM3 11h18',
  };
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
    const path = document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d',symbols[name] ?? symbols.robot); svg.append(path); return svg;
  }
  function avatar(id) { const el=node('span',null,'dw-avatar'); el.dataset.worker=id; el.append(icon('robot')); return el; }
  function roleMark(id) { const el=node('span',roles[id]?.[1] ?? '•','mini-role'); el.dataset.worker=id; return el; }
  function ago(value) {
    if (!value) return 'Chưa cập nhật';
    const seconds=Math.max(0,Math.round((Date.now()-new Date(value).getTime())/1000));
    if (!Number.isFinite(seconds)) return 'Chưa cập nhật';
    if (seconds<60) return 'Vừa xong';
    if (seconds<3600) return Math.floor(seconds/60)+' phút trước';
    if (seconds<86400) return Math.floor(seconds/3600)+' giờ trước';
    return date(value);
  }
  function emptyBlock(symbol,title,description,className='dashboard-empty') {
    const el=node('div',null,className); const image=node('span',null,'empty-symbol'); image.append(icon(symbol));
    el.append(image,node('h3',title),node('p',description)); return el;
  }

  const dashboard = {
    data:null, projectId:'', sequence:0, detailSequence:0, pending:false, view:'open',
    reset() {
      this.sequence++; this.detailSequence++; this.data=null; this.projectId=''; this.pending=false; this.view='open';
      byId('dashboard-project').replaceChildren(option('','Tất cả dự án'));
      byId('dashboard-search').value='';
      byId('dashboard-updated').textContent='';
      byId('dashboard-profile').textContent='';
      byId('dashboard-error').hidden=true;
      byId('dashboard-connection').textContent='Đang kết nối workspace…';
      byId('dashboard-connection').removeAttribute('data-state');
      byId('dashboard-team-summary').textContent='Đang đọc phân công…';
      byId('dashboard-case-summary').textContent='Đang đọc hồ sơ công việc…';
      for (const id of ['dashboard-people','dashboard-attention','dashboard-cases','dashboard-activity','case-detail']) byId(id).replaceChildren();
      byId('attention-count').textContent='—';
      byId('dashboard-sync').disabled=true;
      for (const control of byId('case-view-controls').querySelectorAll('button')) control.setAttribute('aria-pressed',String(control.dataset.view==='open'));
      this.renderMetrics(); this.renderFlow();
    },
    async load(quiet=false) {
      if (!state.user || state.page!=='dashboard') return;
      if (quiet && this.pending) return;
      const sequence=++this.sequence, user=state.user, projectId=this.projectId;
      this.pending=true;
      if (!quiet) byId('dashboard-page').setAttribute('aria-busy','true');
      try {
        const data=await api('/api/dashboard'+(projectId?'?project_id='+encodeURIComponent(projectId):''));
        if (sequence!==this.sequence || state.user!==user || state.page!=='dashboard') return;
        this.data=data; this.render();
        byId('dashboard-error').hidden=true;
      } catch (error) {
        if (sequence!==this.sequence || state.user!==user || state.page!=='dashboard') return;
        // Keep the previous snapshot visible, clearly marked stale. Never turn errors into zeroes.
        byId('dashboard-error').textContent='Không cập nhật được workspace. '+error.message;
        byId('dashboard-error').hidden=false;
        byId('dashboard-connection').dataset.state='error';
        byId('dashboard-connection').textContent=this.data?'Mất kết nối · đang hiển thị lần đọc trước':'Chưa kết nối được workspace';
      } finally {
        if (sequence===this.sequence) { this.pending=false; byId('dashboard-page').removeAttribute('aria-busy'); }
      }
    },
    render() {
      const d=this.data;
      const select=byId('dashboard-project');
      const options=[['','Tất cả dự án'],...d.projects.map(p=>[p.id,p.name])];
      if (!sameData([...select.options].map(o=>[o.value,o.textContent]),options)) {
        select.replaceChildren(...options.map(([id,name])=>option(id,name)));
      }
      select.value=this.projectId;
      if (![...select.options].some(o=>o.value===this.projectId)) { this.projectId=''; select.value=''; }
      byId('dashboard-configure').hidden=!state.user.roles.includes('owner');
      byId('dashboard-connection').dataset.state='ready';
      const selected=d.projects.find(p=>p.id===this.projectId);
      byId('dashboard-connection').textContent=selected
        ? (selected.repo ? selected.repo : selected.name+' · chưa gán repo')
        : d.projects.length ? d.projects.length+' dự án · nguồn theo phân công' : 'Workspace đã kết nối · chưa gán dự án';
      byId('dashboard-updated').textContent='Cập nhật '+ago(d.updated_at).toLocaleLowerCase('vi');
      byId('dashboard-profile').textContent=d.mode.ui_demo?'Demo qua UI · email đang tắt':'Dữ liệu vận hành thực tế';
      this.renderMetrics(d.summary); this.renderFlow(d.employees); this.renderPeople(d.employees);
      this.renderAttention(d.cases); this.renderCases(); this.renderActivity(d.activity);
      const p=this.syncProject();
      byId('dashboard-sync').disabled=!p?.repo || !['owner','assigner'].some(role=>userHas(state.user,role,p.id));
      byId('dashboard-sync').title=!p?'Chọn một dự án để đọc backlog GitHub.':!p.repo?'PM cần gán repo trước.':'Đọc issue từ '+p.repo;
    },
    renderMetrics(summary) {
      const entries=[['work','Hồ sơ đang mở',summary?.open_cases,'Theo dõi xuyên suốt công việc','open'],
        ['waiting','Chờ con người',summary?.awaiting_human,'Phản hồi, tháo gỡ hoặc xác minh','waiting'],
        ['check','Đã xác minh',summary?.verified_cases,'Có kết quả và xác nhận cuối','verified'],
        ['team','DW được bổ nhiệm',summary?.active_employees,'Trên các dự án trong phạm vi','team']];
      byId('dashboard-metrics').replaceChildren(...entries.map(([symbol,label,value,note,kind])=>{
        const card=node('article',null,'dashboard-metric'); card.dataset.kind=kind;
        const mark=node('span',null,'metric-icon'); mark.append(icon(symbol));
        card.append(mark,node('h2',label),node('strong',value==null?'—':numberFormat.format(value)),node('p',note)); return card;
      }));
    },
    renderFlow(employees=[]) {
      const steps=[['DW-T01','Thiết kế test','Yêu cầu & acceptance criteria'],['DW-L01','Review & điều phối','Chấp thuận hoặc yêu cầu sửa'],['DW-A01','Triển khai automation','Script · test local · báo cáo'],['DW-A02','Phân tích test fail','Bằng chứng → đúng người sửa']];
      byId('team-flow').replaceChildren(...steps.map(([id,label,description])=>{
        const employee=employees.find(e=>e.id===id); const row=node('li');
        const control=button('',()=>openEmployee(id),'flow-worker'); control.dataset.worker=id;
        control.dataset.working=String(employee?.state==='working');
        control.setAttribute('aria-label',id+' · '+label+'. '+description);
        control.append(avatar(id),node('strong',id.replace('DW-','')),node('small',label));
        row.append(control,node('span',description,'flow-stage')); return row;
      }));
    },
    renderPeople(employees) {
      const assigned=employees.filter(e=>e.assignments?.some(a=>a.state==='active')).length;
      byId('dashboard-team-summary').textContent=employees.length+' nhân viên số · '+assigned+' người có phân công đang hoạt động';
      const sorted=[...employees].sort((a,b)=>roleOrder.indexOf(a.id)-roleOrder.indexOf(b.id));
      byId('dashboard-people').replaceChildren(...sorted.map(e=>{
        const control=button('',()=>openEmployee(e.id),'colleague-card'); control.dataset.worker=e.id; control.dataset.state=e.state;
        control.append(avatar(e.id),node('strong',e.name),node('span',roles[e.id]?.[0] ?? e.job_title,'colleague-role'),
          node('span',employeeStates[e.state] ?? e.state,'colleague-state'));
        control.title=e.id+' · '+(e.mission ?? ''); return control;
      }));
    },
    renderAttention(cases) {
      const items=cases.filter(c=>['waiting_human','blocked','awaiting_verification'].includes(c.state) &&
        (c.assignee===state.user.id || c.owner===state.user.id || c.can_verify));
      byId('attention-count').textContent=items.length;
      const list=byId('dashboard-attention');
      if (!items.length) {
        const empty=node('div',null,'attention-empty'); const mark=node('span',null,'empty-symbol'); mark.append(icon('check'));
        empty.append(mark,node('strong',this.data.projects.length?'Bạn đã bắt kịp công việc':'Sẵn sàng cho dự án đầu tiên'),node('p',this.data.projects.length?'Khi cần quyết định hoặc phản hồi, công việc sẽ xuất hiện ở đây.':'Gán dự án để bắt đầu nhận các đề nghị từ đội ngũ.'));
        list.replaceChildren(empty); return;
      }
      list.replaceChildren(...items.slice(0,4).map(c=>{
        const item=node('article',null,'attention-item');
        item.append(button(c.title,()=>this.openCase(c.id),'text-button'),node('small',caseStates[c.state]+' · '+(c.current_worker_id ?? personName(c.assignee)))); return item;
      }));
    },
    renderCases() {
      if (!this.data) return;
      const query=byId('dashboard-search').value.trim().toLocaleLowerCase('vi');
      const cases=this.data.cases.filter(c=>(this.view==='all'||!['verified','superseded'].includes(c.state)) &&
        (!query || [c.title,c.id,c.current_worker_id,c.assignee].filter(Boolean).join(' ').toLocaleLowerCase('vi').includes(query)));
      byId('dashboard-case-summary').textContent=this.data.cases.length
        ? 'Hiển thị '+cases.length+' trong '+this.data.cases.length+' hồ sơ gần đây.' : 'Mỗi hồ sơ giữ xuyên suốt một vấn đề.';
      const container=byId('dashboard-cases');
      container.classList.toggle('has-cases',cases.length>0);
      if (cases.length) {
        container.tabIndex=0;container.setAttribute('role','region');container.setAttribute('aria-label','Danh sách hồ sơ công việc, cuộn để xem thêm');
      } else {
        container.removeAttribute('tabindex');container.removeAttribute('role');container.removeAttribute('aria-label');
      }
      if (!cases.length) {
        const hasProjects=this.data.projects.length>0;
        const empty=emptyBlock('folder',query?'Không tìm thấy công việc':hasProjects?'Chưa có hồ sơ trong phạm vi này':'Bắt đầu với dự án đầu tiên',
          query?'Thử một từ khóa khác hoặc xem tất cả hồ sơ.':hasProjects?'Gán repo và bổ nhiệm DW trong Dự án. Issue thực tế sẽ được theo dõi từ GitHub được phân công.':'PM gán repo GitHub, bổ nhiệm các DW và bật theo dõi. Cả đội tiếp nhận backlog thật từ đúng dự án.');
        if (!query) {
          const steps=node('div',null,'onboarding-steps');
          ['Gán repo','Bổ nhiệm DW','Theo dõi công việc'].forEach((text,index)=>{const s=node('span'); s.append(node('b',index+1),node('span',text)); steps.append(s);});
          empty.append(steps);
          if (state.user.roles.includes('owner')) empty.append(button(hasProjects?'Thiết lập dự án':'Gán dự án',()=>hasProjects?navigate('projects',this.projectId||undefined):editProject(),'button'));
        }
        container.replaceChildren(empty); return;
      }
      const table=node('table',null,'dashboard-case-table'),head=node('thead'),headers=node('tr');
      ['Công việc','Phụ trách','Trạng thái','Cập nhật'].forEach((text,i)=>{const th=node('th',text,i===3?'case-updated':null);th.scope='col';headers.append(th);});head.append(headers);
      const body=node('tbody');
      cases.forEach(c=>{
        const row=node('tr'),title=node('td'); title.append(button(c.title,()=>this.openCase(c.id),'text-button case-title-button'));
        const p=this.data.projects.find(p=>p.id===c.project_id);title.append(node('span',p?.name ?? 'Dự án','case-source-label'));
        const status=node('td');status.append(badge(c.state,caseStates));
        const responsible=['waiting_human','blocked','awaiting_verification','verified'].includes(c.state)
          ? personName(c.assignee||c.owner) : c.current_worker_id ?? personName(c.assignee);
        row.append(title,node('td',responsible),status,node('td',ago(c.updated_at),'case-updated'));body.append(row);
      });
      table.append(head,body);container.replaceChildren(table);
    },
    renderActivity(activity) {
      const list=byId('dashboard-activity');
      if (!activity.length) { list.replaceChildren(node('li','Chưa có hoạt động. Các sự kiện thật của dự án sẽ xuất hiện tại đây.','activity-empty')); return; }
      list.replaceChildren(...activity.slice(0,5).map(e=>{
        const item=node('li',null,'activity-event'),content=node('div'),description=node('p');
        description.append(node('strong',e.actor?.startsWith('DW-')?e.actor:personName(e.actor)),document.createTextNode(' · '+(activityLabels[e.action] ?? 'Đã cập nhật công việc')));
        content.append(description,node('small',ago(e.created_at)));item.append(roleMark(e.actor),content);return item;
      }));
    },
    syncProject() { return this.data?.projects.find(p=>p.id===this.projectId) ?? (this.data?.projects.length===1?this.data.projects[0]:null); },
    async sync() {
      const p=this.syncProject(); if (!p?.repo) return;
      const result=await api('/api/projects/'+encodeURIComponent(p.id)+'/sync','POST');
      await this.load();notify('Đã đọc GitHub của '+p.repo+'. Tiếp nhận '+result.created+' phần việc mới.');
    },
    async openCase(id) {
      const request=++this.detailSequence,user=state.user;
      const dialog=byId('case-dialog'); byId('case-detail').replaceChildren(node('p','Đang đọc hồ sơ…','muted'));
      if (!dialog.open) dialog.showModal();
      try {
        const detail=await api('/api/cases/'+encodeURIComponent(id));
        if (request!==this.detailSequence || user!==state.user || !dialog.open) return;
        const {case:c,steps,attestations}=detail,root=node('div'),header=node('div',null,'case-detail-header');
        header.append(badge(c.state,caseStates),node('h3',c.title),node('p','Chủ sở hữu hồ sơ: '+personName(c.owner)),node('p','Phụ trách hiện tại: '+personName(c.assignee||c.owner)));
        const summary=node('div',null,'detail-pane-content');
        if (c.blocker) {const block=node('section',null,'case-detail-block');block.append(node('h3','Cần tháo gỡ'),node('p',c.blocker));summary.append(block);}
        const section=node('section',null,'case-detail-block'),list=node('ol',null,'case-detail-steps');section.append(node('h3','Các phần việc trong hồ sơ'));
        steps.forEach(step=>{const item=node('li');item.append(roleMark(step.worker_id),button(step.worker_id,async()=>{dialog.close();await openJob(step.job_id);},'text-button'),badge(step.status,statuses));list.append(item);});section.append(list);summary.append(section);
        const verification=node('section',null,'case-detail-block');verification.append(node('h3','Xác minh đã ghi nhận'));
        if (attestations.length) attestations.forEach(a=>verification.append(node('p',personName(a.actor)+' · '+a.note+'\n'+(a.evidence??[]).join('\n'),'case-verification')));
        else verification.append(node('p','Chưa có xác minh được ghi nhận cho hồ sơ này.','muted'));
        root.append(header,window.DWWorkspace ? window.DWWorkspace.detailTabs('case-'+c.id,[['Tiến trình ('+steps.length+')',summary],['Xác minh ('+attestations.length+')',verification]]) : summary);
        const actions=node('div',null,'actions');
        const row=this.data?.cases.find(item=>item.id===c.id);
        if (row?.can_verify) actions.append(button('Xác minh kết quả',()=>this.caseAction(c,'verify'),'button primary'));
        if (row?.can_reopen) actions.append(button('Mở lại hồ sơ',()=>this.caseAction(c,'reopen')));
        if (c.state==='awaiting_verification') root.append(node('p','Xác minh cần bằng chứng và xác nhận của người chịu trách nhiệm. File báo cáo ghi lại kết quả hiện có.','muted'));
        root.append(actions);byId('case-detail').replaceChildren(root);
      } catch (error) { if (request===this.detailSequence) byId('case-detail').replaceChildren(node('p',error.message,'form-error')); }
    },
    caseAction(c,action) {
      const verify=action==='verify';
      const fields=[field(verify?'Kết quả xác minh':'Lý do mở lại','note',{multiline:true,required:true})];
      if (verify) fields.push(field('Bằng chứng (mỗi dòng một nội dung hoặc liên kết)','evidence',{multiline:true,required:true}));
      openEditor(verify?'Xác minh kết quả cuối':'Mở lại hồ sơ',fields,verify?'Ghi nhận xác minh':'Mở lại',async(data)=>{
        const payload={note:String(data.get('note')??'').trim()};
        if (verify) payload.evidence=String(data.get('evidence')??'').split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
        await api('/api/cases/'+encodeURIComponent(c.id)+'/'+action,'POST',payload);
        await this.load();await this.openCase(c.id);notify(verify?'Đã ghi nhận xác minh cùng bằng chứng.':'Đã mở lại hồ sơ để tiếp tục theo dõi.');
      });
    },
  };
  window.DWDashboard=dashboard;
  bindAction('dashboard-tab',()=>navigate('dashboard'));
  bindAction('dashboard-refresh',()=>dashboard.load(),true);
  bindAction('dashboard-configure',()=>editProject());
  bindAction('dashboard-team-link',()=>navigate('team'));
  bindAction('workflow-guide',async()=>{await navigate('dashboard');byId('cycle-title').scrollIntoView({block:'center'});});
  bindAction('dashboard-handoffs',()=>navigate('handoffs'));
  bindAction('dashboard-sync',()=>dashboard.sync(),true);
  bindAction('flow-strategy',()=>openEmployee('DW-M01'));
  bindAction('flow-bug',()=>openEmployee('DW-T02'));
  bindAction('flow-reporter',()=>openEmployee('DW-P01'));
  byId('dashboard-project').addEventListener('change',event=>{dashboard.projectId=event.target.value;void run(()=>dashboard.load());});
  byId('dashboard-search').addEventListener('input',()=>dashboard.renderCases());
  for (const control of byId('case-view-controls').querySelectorAll('button')) control.addEventListener('click',()=>{
    dashboard.view=control.dataset.view;
    for (const other of byId('case-view-controls').querySelectorAll('button')) other.setAttribute('aria-pressed',String(other===control));
    dashboard.renderCases();
  });
  document.addEventListener('keydown',event=>{
    if ((event.ctrlKey||event.metaKey) && event.key.toLowerCase()==='k' && state.page==='dashboard' && state.user && !readingDialog()) {event.preventDefault();byId('dashboard-search').focus();}
  });
  dashboard.renderMetrics();dashboard.renderFlow();
  if (state.user && state.page==='dashboard') void dashboard.load();
})();
