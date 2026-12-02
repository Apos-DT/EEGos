(() => {
  const $ = id => document.getElementById(id);
  const source = $('sourceBrowser').dataset.source;
  const api = `/api/datasets/catalog/${encodeURIComponent(source)}`;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels = {neutral:'平静',sadness:'悲伤',sad:'悲伤',fear:'恐惧',joy:'快乐',surprise:'惊讶',anger:'愤怒',disgust:'厌恶',
    neu:'中性',ang:'愤怒',hap:'快乐',exc:'兴奋',fru:'挫败',fea:'恐惧',sur:'惊讶',dis:'厌恶',xxx:'未定',oth:'其他',
    Joyful:'快乐',Neutral:'中性',Mad:'愤怒',Sad:'悲伤',Scared:'恐惧',Powerful:'自信',Peaceful:'平和'};
  const kindNames = {eeg_raw_data:'原始 EEG',eeg_feature_smooth:'EEG 特征',eye_raw_data:'原始眼动',eye_feature_smooth:'眼动特征'};
  const name = value => kindNames[value] || labels[value] && `${labels[value]} · ${value}` || value;
  const partitionName = value => ({train:'训练集',dev:'验证集',test:'测试集'}[value] || (/^[123]$/.test(value) ? `会话 ${value}` : value));
  let offset = 0, pageData = null, generation = 0, detailGeneration = 0, debounce;
  function options(element, rows, title, label) {
    const value = element.value;
    element.replaceChildren(new Option(title, ''), ...rows.map(r => new Option(`${label(r.id)} (${r.count})`, r.id)));
    if (rows.some(r => r.id === value)) element.value = value;
  }
  const fileMode = ['seed-iv','noxi'].includes(source);
  $('sourceHead').innerHTML = fileMode ? '<tr><th>文件 / 被试</th><th>会话 / 类型</th></tr>' : '<tr><th>发言 / 说话人</th><th>情绪</th></tr>';
  function clearDetail() {
    detailGeneration++;
    $('sourceDetail').querySelectorAll('video,audio').forEach(m => { m.pause(); m.removeAttribute('src'); m.load(); });
    $('sourceDetail').replaceChildren();
  }
  async function load() {
    const version = ++generation;
    clearDetail();
    $('sourceError').hidden = true;
    $('sourceCount').textContent = '正在读取…';
    $('sourceRows').innerHTML = '';
    $('sourcePrev').disabled = $('sourceNext').disabled = true;
    const params = new URLSearchParams({partition:$('sourcePartition').value,group:$('sourceGroup').value,
      emotion:$('sourceEmotion').value,query:$('sourceQuery').value,offset,limit:30});
    try {
      const data = await EEG.api(`${api}/browse?${params}`);
      if (version !== generation) return;
      pageData = data;
      options($('sourcePartition'), data.partitions, '全部', partitionName);
      options($('sourceGroup'), data.groups, '全部', name);
      options($('sourceEmotion'), data.emotions, '全部', name);
      $('sourceStats').innerHTML = [[data.summary.samples,fileMode?'文件':'发言'],[data.summary.groups,({meld:'对话',emorynlp:'场景',iemocap:'对话','seed-iv':'会话 × 数据类型',noxi:'目录'})[source]],[data.summary.partitions,['meld','emorynlp'].includes(source)?'划分':'会话']].map(([n,l])=>`<span class="source-stat"><strong>${n.toLocaleString()}</strong> ${l}</span>`).join('');
      $('sourceNotice').textContent = data.notes.join(' ');
      $('sourceCount').textContent = `${data.total.toLocaleString()} 项匹配`;
      $('sourceRows').innerHTML = data.rows.map((r,i) => `<tr data-sample="${i}"><td><button type="button" class="source-sample" aria-label="查看样本 ${escape(r.id)}" aria-pressed="false">${escape(fileMode?r.text:r.id)}</button><div class="source-context">${escape(r.speaker)}</div>${!fileMode?`<div class="source-snippet">${escape(r.text.slice(0,140))}${r.text.length>140?'…':''}</div>`:''}</td><td>${escape(fileMode?name(r.group):name(r.emotion))}<div class="source-context">${escape(partitionName(r.partition))} · ${escape(fileMode?'':r.group)}</div></td></tr>`).join('');
      $('sourceEmpty').hidden = data.rows.length > 0;
      $('sourceEmpty').textContent = data.summary.samples === 0 ? (data.notes.join(' ') || '尚未发现可浏览的数据。') : '没有符合条件的数据。';
      $('sourcePage').textContent = data.total ? `${Math.floor(offset/30)+1} / ${Math.ceil(data.total/30)} 页` : '0 项';
      $('sourcePrev').disabled = offset === 0;
      $('sourceNext').disabled = offset + 30 >= data.total;
      if (data.rows.length) show(0); else $('sourceDetail').innerHTML = '<p class="muted">没有可预览的样本。</p>';
    } catch (error) {
      if (version !== generation) return;
      $('sourceError').textContent = `读取失败：${error.message}`;
      $('sourceError').hidden = false;
      $('sourceCount').textContent = '读取失败';
      $('sourceEmpty').hidden = true;
      $('sourceDetail').textContent = '请点击刷新重试。';
    }
  }
  async function show(index) {
    clearDetail();
    const version = detailGeneration;
    const row = pageData.rows[index];
    [...$('sourceRows').rows].forEach((tr,i)=>{
      tr.classList.toggle('selected',i===index);
      tr.querySelector('.source-sample').setAttribute('aria-pressed',String(i===index));
    });
    const details = {'划分 / 会话':partitionName(row.partition),[source==='seed-iv'?'数据类型':'对话 / 场景']:name(row.group),
      ...(row.speaker?{[source==='seed-iv'?'被试':'说话人']:row.speaker}:{}),...(row.emotion?{'情绪':name(row.emotion)}:{}),...(row.sentiment?{'情感倾向':row.sentiment}:{}),...Object.fromEntries(Object.entries(row.details).map(([k,v])=>[k,k==='文件大小'||k==='字节数'?`${(Number(v)/1024/1024).toFixed(2)} MB`:v]))};
    const detailNames = {Season:'季',Episode:'集',StartTime:'原剧开始时间',EndTime:'原剧结束时间'};
    $('sourceDetail').innerHTML = `<h4>${escape(fileMode?row.text:row.id)}</h4>${!fileMode?`<div class="source-transcript">${escape(row.text || '没有转写文本')}</div>`:''}<dl class="source-meta">${Object.entries(details).map(([k,v])=>`<div class="source-meta-item"><dt>${escape(detailNames[k]||k)}</dt><dd>${escape(v)}</dd></div>`).join('')}</dl>${row.media_note?`<p class="muted">${escape(row.media_note)}</p>`:''}<div id="sourceAssets"></div>`;
    if (source === 'seed-iv') { await matView(row,version); return; }
    for (const asset of row.assets) {
      const section = document.createElement('div'); section.className = 'source-media';
      const title = document.createElement('h4'); title.textContent = asset.label; section.append(title);
      $('sourceAssets').append(section);
      if (asset.kind === 'text') {
        try {
          const data = await EEG.api(`${api}/text/${encodeURIComponent(asset.token)}`);
          if (version !== detailGeneration) return;
          const pre = document.createElement('pre'); pre.textContent = data.text; section.append(pre);
          if(data.truncated) {const note=document.createElement('p');note.className='muted small';note.textContent='仅显示开头 16 KB';section.append(note);}
        } catch(error) { section.append(document.createTextNode(`无法预览：${error.message}`)); }
      } else {
        const media = document.createElement(asset.kind); media.controls = true;
        media.setAttribute('controlslist','nodownload');
        media.preload = asset.format==='avi'?'none':'metadata';
        let url = `${api}/media/${encodeURIComponent(asset.token)}`;
        if(asset.kind==='video' && Number.isFinite(row.start)) url += `#t=${row.start},${row.end}`;
        media.src = url; section.append(media);
        const note = document.createElement('p'); note.className='muted small';
        note.textContent=asset.format==='avi'?'AVI 可能不受浏览器支持；可用上方 WAV 试听发言。':'';
        media.addEventListener('error',()=>{note.textContent='浏览器无法播放此媒体格式或文件不可用。';});
        section.append(note);
      }
    }
  }
  async function matView(row, version) {
    const target = $('sourceAssets'); target.textContent='正在读取 MAT 变量…';
    try {
      const info = await EEG.api(`${api}/mat/${encodeURIComponent(row.id)}`);
      if(version!==detailGeneration)return;
      target.innerHTML='<div class="source-mat-controls"><div class="field"><label for="matVariable">试次 / 变量</label><select class="select" id="matVariable"></select></div><div class="field"><label for="matChannel">通道 / 指标</label><select class="select" id="matChannel"><option value="0">0</option></select></div><div class="field"><label for="matBand">频带</label><select class="select" id="matBand"><option value="0">0</option></select></div></div><p id="matShape" class="muted small"></p><canvas id="matPlot" class="source-plot" aria-label="所选变量数值预览" role="img"></canvas><p id="matNote" class="muted small"></p>';
      const variable=$('matVariable'), channel=$('matChannel'), band=$('matBand');
      variable.replaceChildren(...info.variables.map(v=>new Option(`${v.name} · ${v.shape.join(' × ')}`,v.name)));
      if(!info.variables.length){target.textContent='没有可查看的变量';return;}
      let plotGeneration=0;
      async function plot(reset=false) {
        const plotVersion=++plotGeneration;
        if(reset){channel.value='0';band.value='0';}
        $('matNote').textContent='正在读取所选变量…';
        try {
          const data=await EEG.api(`${api}/mat/${encodeURIComponent(row.id)}?${new URLSearchParams({variable:variable.value,channel:channel.value||0,band:band.value||0})}`);
          if(version!==detailGeneration || plotVersion!==plotGeneration)return;
          const p=data.preview;
          [ [channel,p.channel_names], [band,p.band_names] ].forEach(([select,names])=>{const value=select.value;select.replaceChildren(...names.map((label,i)=>new Option(label,String(i))));select.value=value||'0';});
          $('matShape').textContent=`形状 ${p.shape.join(' × ')} · ${p.points.toLocaleString()} 点${p.emotion?' · 试次 '+p.trial+' · '+p.emotion:''}`;
          $('matNote').textContent=p.note;
          drawPlot($('matPlot'),p);
        } catch(error){if(version===detailGeneration && plotVersion===plotGeneration){$('matNote').textContent=`预览不可用：${error.message}`;const c=$('matPlot');c.getContext('2d').clearRect(0,0,c.width,c.height);}}
      }
      variable.addEventListener('change',()=>plot(true)); channel.addEventListener('change',()=>plot()); band.addEventListener('change',()=>plot());
      await plot();
    } catch(error) {if(version===detailGeneration)target.textContent=`读取失败：${error.message}`;}
  }
  function drawPlot(canvas,p) {
    const width=Math.max(300,canvas.clientWidth),height=220,scale=window.devicePixelRatio||1;
    canvas.width=width*scale;canvas.height=height*scale;
    const ctx=canvas.getContext('2d');ctx.scale(scale,scale);
    const finite=p.y.filter(Number.isFinite);
    if(!finite.length)return;
    const min=Math.min(...finite),max=Math.max(...finite),span=max-min||1;
    ctx.strokeStyle='#d8e2eb';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(52,12);ctx.lineTo(52,190);ctx.lineTo(width-12,190);ctx.stroke();
    const type=getComputedStyle(document.documentElement);
    ctx.fillStyle=type.getPropertyValue('--text-tertiary').trim()||'#475569';
    ctx.font=`${type.getPropertyValue('--text-caption').trim()||'12px'} ${type.getPropertyValue('--font-sans').trim()||'sans-serif'}`;ctx.fillText(max.toPrecision(4),3,20);ctx.fillText(min.toPrecision(4),3,184);ctx.fillText('0',52,208);ctx.fillText(String(p.points-1),width-60,208);
    ctx.strokeStyle='#0c7368';ctx.lineWidth=1.3;ctx.beginPath();let connected=false;
    p.y.forEach((value,i)=>{if(!Number.isFinite(value)){connected=false;return;}const x=52+(width-68)*p.x[i]/Math.max(1,p.points-1),y=184-(value-min)/span*164;if(connected)ctx.lineTo(x,y);else ctx.moveTo(x,y);connected=true;});ctx.stroke();
  }
  $('sourceRows').addEventListener('click',event=>{
    const row=event.target.closest('tr[data-sample]');
    if(row){
      show(Number(row.dataset.sample));
      if(window.matchMedia('(max-width:760px)').matches)$('sourceDetail').closest('section').scrollIntoView({behavior:'smooth',block:'start'});
    }
  });
  ['sourcePartition','sourceGroup','sourceEmotion'].forEach(id=>$(id).addEventListener('change',()=>{if(id==='sourcePartition'){$('sourceGroup').value='';$('sourceEmotion').value='';}offset=0;load();}));
  $('sourceQuery').addEventListener('input',()=>{clearTimeout(debounce);debounce=setTimeout(()=>{offset=0;load();},300);});
  $('sourcePrev').addEventListener('click',()=>{offset=Math.max(0,offset-30);load();});
  $('sourceNext').addEventListener('click',()=>{offset+=30;load();});
  $('sourceRefresh').addEventListener('click',()=>{offset=0;load();});
  load();
})();
