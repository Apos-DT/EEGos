/* Read-only live task summary for the workflow homepage. */
(() => {
  const list = document.getElementById('wbTaskList');
  const count = document.getElementById('wbTaskCount');
  if (!list || !count) return;
  let timer, pending = false, stopped = false;
  const statusNames = {queued:'排队中',running:'运行中',cancelling:'终止中',unknown:'状态待确认'};
  function message(text) {
    const p = document.createElement('p'); p.className = 'wb-status-message';
    const dot = document.createElement('i'); dot.className = 'wb-dot';
    p.append(dot,document.createTextNode(text)); list.replaceChildren(p);
  }
  function render(data) {
    const jobs = Array.isArray(data.jobs) ? data.jobs : [];
    count.textContent = data.process_scan_ok === false && !jobs.length ? '—' : String(jobs.length);
    if (!jobs.length) {
      message(data.process_scan_ok === false ? '暂无受管任务；独立训练进程状态暂不可确认。' : '暂无活动任务');
      return;
    }
    const rows = jobs.slice(0,2).map(job => {
      const row = document.createElement('div'); row.className = 'wb-task-row';
      const heading = document.createElement('div'); heading.className = 'wb-task-name';
      const title = document.createElement('strong'); title.textContent = job.title || '后台任务';
      const state = document.createElement('span'); state.className = 'wb-task-state'; state.textContent = statusNames[job.status] || '状态待确认';
      heading.append(title,state); row.append(heading);
      const progress = job.progress || {};
      if (Number.isFinite(progress.fraction) && progress.fraction >= 0 && progress.fraction <= 1) {
        const track = document.createElement('div'); track.className = 'wb-score-track';
        track.setAttribute('role','progressbar'); track.setAttribute('aria-label',title.textContent);
        track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax','100');track.setAttribute('aria-valuenow',String(Math.round(progress.fraction*100)));
        const bar = document.createElement('span'); bar.className = 'wb-acc'; bar.style.width = `${progress.fraction*100}%`; track.append(bar); row.append(track);
      }
      if (progress.note) {const note=document.createElement('span');note.className='wb-task-progress';note.textContent=progress.note;row.append(note);}
      return row;
    });
    list.replaceChildren(...rows);
    if (jobs.length > 2) {
      const more=document.createElement('p');more.className='wb-status-message';more.textContent=`另有 ${jobs.length-2} 项活动任务，可在任务记录中查看。`;list.append(more);
    }
    if (data.process_scan_ok === false) {const warning=document.createElement('p');warning.className='wb-status-message';warning.textContent='独立训练进程状态暂不可确认。';list.append(warning);}
  }
  async function refresh() {
    if (pending || stopped || document.hidden) return;
    pending = true;
    try {
      const data = await EEG.api('/api/dashboard/queue');
      if (!stopped) render(data);
    } catch (_) {
      if (!stopped) {count.textContent='—';message('任务状态暂不可用，请到系统状态查看。');}
    } finally {
      pending=false;
      if(!stopped) {clearTimeout(timer);timer=setTimeout(refresh,15000);}
    }
  }
  function fitOverviewRows() {
    for (const selector of ['.wb-run-list', '.wb-dataset-list']) {
      const container = document.querySelector(selector);
      if (!container || !container.getBoundingClientRect().width) continue;
      const rows = Array.from(container.children);
      rows.forEach(row => { row.hidden = false; });
      const bottom = container.getBoundingClientRect().bottom;
      rows.forEach((row, index) => {
        if (index && row.getBoundingClientRect().bottom > bottom + 1) row.hidden = true;
      });
    }
  }
  const rowObserver = new ResizeObserver(fitOverviewRows);
  document.querySelectorAll('.wb-run-list,.wb-dataset-list').forEach(element => rowObserver.observe(element));
  document.fonts.ready.then(fitOverviewRows);
  fitOverviewRows();
  const explanation = document.querySelector('.wb-explainer');
  document.addEventListener('keydown',event=>{if(event.key==='Escape' && explanation)explanation.open=false;});
  document.addEventListener('click',event=>{if(explanation && !explanation.contains(event.target))explanation.open=false;});
  const tabs = Array.from(document.querySelectorAll('[data-wb-view]'));
  function selectView(tab) {
    document.querySelector('.workbench').dataset.view = tab.dataset.wbView;
    fitOverviewRows();
    tabs.forEach(button => {const selected = button === tab;button.setAttribute('aria-selected',String(selected));button.tabIndex = selected ? 0 : -1;});
  }
  tabs.forEach((tab,index) => {
    tab.addEventListener('click',()=>selectView(tab));
    tab.addEventListener('keydown',event=>{
      let next;
      if(event.key==='ArrowRight')next=(index+1)%tabs.length;
      if(event.key==='ArrowLeft')next=(index+tabs.length-1)%tabs.length;
      if(event.key==='Home')next=0;
      if(event.key==='End')next=tabs.length-1;
      if(next!==undefined){event.preventDefault();selectView(tabs[next]);tabs[next].focus();}
    });
  });
  document.getElementById('workbenchRefresh')?.addEventListener('click',()=>window.location.reload());
  document.addEventListener('visibilitychange',()=>{clearTimeout(timer);if(!document.hidden)refresh();});
  window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(timer);});
  window.addEventListener('pageshow',()=>{if(stopped){stopped=false;refresh();}});
  refresh();
})();
