'use strict';
let state=null,tab='dashboard',editing=null,csrf='',busy=false,dashboardDraft=[],dashboardDraftProfile=null;
let profileName='',profilePrompted=false;
const profileStorageKey='tellstick.profile.v1';
try{const saved=localStorage.getItem(profileStorageKey);if(saved&&saved.length<=60)profileName=saved}catch{}
const $=s=>document.querySelector(s);
const h=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const on=v=>v===true||v===1||v==='1';
const names={dashboard:'Dashboard',devices:'Devices',schedules:'Schedules',events:'Events',sensors:'Sensors',activity:'Activity'};
const action=v=>({1:'On',2:'Off',16:'Dim'}[Number(v)]||'Unknown');
const collator=new Intl.Collator('sv',{numeric:true,sensitivity:'base'});
const byName=items=>[...items].sort((a,b)=>collator.compare(a.name||'',b.name||'')||String(a.id).localeCompare(String(b.id)));
const deviceName=id=>state.devices.find(d=>String(d.id)===String(id))?.name||'Unknown device';
const sensorName=id=>{let s=state.sensors.find(s=>String(s.id)===String(id));return s?.name||`${s?.protocol||'Sensor'} · ${s?.sensorId||id}`};
const openHistories=new Set(),historyRanges=new Map(),historyCache=new Map(),chartSelections=new Map();
let learningSession=0,learningActive=false,learningBusy=false,learningSignature='';
function stopSensorLearning(){learningActive=false;learningSession++;learningBusy=false;learningSignature=''}
async function refreshSensorLearning(){
  if(!learningActive||learningBusy||!$('#editor').open||!$('#sensor-learning'))return;
  const session=learningSession;learningBusy=true;
  try{
    const response=await fetch('/api/sensors/learn');
    if(!response.ok)throw new Error('Unable to read recent sensors');
    const result=await response.json();
    if(session!==learningSession||!learningActive||!$('#editor').open)return;
    const list=$('#sensor-learning-list'),chosen=$('#edit-form [name=sensorId]').value;
    const signature=JSON.stringify([result.candidates,chosen]);
    $('#sensor-learning-status').textContent=result.candidates.length?`Receiving · ${result.candidates.length} recent sensor${result.candidates.length===1?'':'s'} · updates every 5 seconds`:'Listening… waiting for a valid sensor broadcast.';
    if(signature===learningSignature)return;
    learningSignature=signature;
    const scroll=list.scrollTop,focused=list.contains(document.activeElement)?document.activeElement.dataset.learnId:null;
    list.innerHTML=result.candidates.map(s=>{
      const other=s.assigned.filter(a=>String(a.id)!==String(editing.id));
      const assigned=s.assigned.map(a=>a.name).join(', '),selected=chosen===s.sensorId;
      return `<article class="learning-candidate"><div><strong>ID ${h(s.sensorId)}</strong><span class="learning-reading">${h(s.temp)} °C · ${h(s.humidity??'—')} %</span><p class="detail">${assigned?'Assigned to '+h(assigned):'Unassigned'} · Last heard ${h(new Intl.DateTimeFormat('en-GB',{timeZone:state.status.timezone,hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(new Date(s.lastReceived*1000)))}</p><p class="detail">${h(s.count)} received · Temperature ${h(s.minTemp)} to ${h(s.maxTemp)} °C</p></div><button type="button" class="secondary" data-learn-id="${h(s.sensorId)}" ${other.length?'disabled':''} aria-label="Use sensor ID ${h(s.sensorId)}">${other.length?'In use':selected?'Selected':'Use ID'}</button></article>`;
    }).join('');
    list.scrollTop=scroll;
    list.querySelectorAll('[data-learn-id]').forEach(button=>button.onclick=()=>{
      $('#edit-form [name=sensorId]').value=button.dataset.learnId;
      $('#sensor-learning-choice').textContent=`ID ${button.dataset.learnId} selected. Save to apply; Cancel leaves this sensor unchanged.`;
      learningSignature='';refreshSensorLearning();
    });
    if(focused)Array.from(list.querySelectorAll('[data-learn-id]')).find(b=>b.dataset.learnId===focused)?.focus({preventScroll:true});
  }catch(error){if(session===learningSession&&learningActive)$('#sensor-learning-status').textContent=error.message}
  finally{if(session===learningSession)learningBusy=false}
}
function setupSensorLearning(){
  stopSensorLearning();
  const button=$('#learn-sensor'),panel=$('#sensor-learning'),protocol=$('#edit-form [name=protocol]');
  const supported=()=>{button.hidden=protocol.value!=='fineoffset';if(button.hidden){stopSensorLearning();panel.hidden=true;button.setAttribute('aria-expanded','false')}};
  protocol.onchange=supported;supported();
  button.onclick=()=>{
    if(learningActive){stopSensorLearning();panel.hidden=true;button.setAttribute('aria-expanded','false');return}
    learningActive=true;learningSession++;learningSignature='';panel.hidden=false;button.setAttribute('aria-expanded','true');refreshSensorLearning();
  };
}
function dateText(seconds,full=false){if(!seconds)return '—';return new Intl.DateTimeFormat('en-GB',{timeZone:state.status.timezone,day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',...(full?{year:'numeric'}:{})}).format(new Date(seconds*1000))}
function timeText(seconds){return new Intl.DateTimeFormat('en-GB',{timeZone:state.status.timezone,hour:'2-digit',minute:'2-digit'}).format(new Date(seconds*1000))}
function toast(text){$('#toast').textContent=text;$('#toast').classList.add('show');setTimeout(()=>$('#toast').classList.remove('show'),4500)}
async function post(path,data){const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)});const value=await response.json();if(!response.ok)throw new Error(value.error||'Operation failed');return value}
async function refresh(){
  if(busy)return;busy=true;const requestedProfile=profileName;
  try{
    const response=await fetch('/api/state'+(requestedProfile?'?profile='+encodeURIComponent(requestedProfile):''));
    if(!response.ok)throw new Error('Controller unavailable');
    const nextState=await response.json();
    if(requestedProfile!==profileName)return;
    state=nextState;csrf=state.csrf;render();
  }catch(error){$('#service-status').textContent='Connection unavailable';$('#service-status').className='pill warn'}
  finally{busy=false}
}
function switchTab(value){tab=value;$('#search').value='';if(state)render()}
function render(){
  const s=state.status;
  $('#hardware-notice').hidden=!!s.rf_enabled;
  $('#title').textContent=names[tab];$('#subtitle').textContent=`${s.location_name} · ${s.timezone}`;
  const live=s.scheduler_heartbeat&&s.now-s.scheduler_heartbeat<10;
  const ruleError=!!s.scheduler_error||!!s.rule_errors?.length;
  $('#service-status').textContent=live?(ruleError?'Rules need review':'Service running'):'Service not responding';
  $('#service-status').className='pill'+(live&&!ruleError?'':' warn');
  $('#pause').textContent=s.scheduler_enabled?'Pause automations':'Resume automations';
  $('#receiver-status').textContent=`Receiver: ${s.receiver_status}${s.receiver_last_event?' · last frame '+timeText(s.receiver_last_event):''}`;
  $('#clock').textContent=dateText(s.now,true);$('#search').placeholder=`Search ${names[tab].toLowerCase()}…`;
  $('#profile').disabled=false;$('#profile').textContent=state.profile?'User: '+state.profile.name:'Choose user';
  $('#profile').title=state.profile?'Change user (currently '+state.profile.name+')':'Choose user';
  $('#customize').disabled=!state.profile;
  $('#customize').hidden=tab!=='dashboard';$('#add').hidden=!['devices','schedules','events','sensors'].includes(tab);
  $('#add').textContent='+ Add '+({devices:'device',schedules:'schedule',events:'event',sensors:'sensor'}[tab]||'');
  document.querySelectorAll('nav button').forEach(b=>{b.classList.toggle('selected',b.dataset.tab===tab);b.setAttribute('aria-current',b.dataset.tab===tab?'page':'false')});
  if(!document.activeElement?.matches('#content select'))renderContent();
  if(!state.profile&&!profilePrompted)openProfile();
}
function filtered(items,text){const q=$('#search').value.toLocaleLowerCase();return items.filter(x=>String(text(x)).toLocaleLowerCase().includes(q))}
function deviceCard(d,editable=true){
  const label=(d.state==='mixed'?'Mixed':action(d.state))+(Number(d.state)===16&&d.statevalue!=null?' · '+Math.round(Number(d.statevalue)/255*100)+'%':'');
  return `<article class="card device-card" data-device-card="${h(d.id)}"><div class="card-top"><div class="device-icon" aria-hidden="true">${d.protocol==='group'?'▦':'◈'}</div><div class="card-name"><h3>${h(d.name)}</h3>${editable?`<p class="detail">${h(d.protocol==='group'?'Group':d.protocol+' · '+(d.model||'switch'))}</p>`:''}</div>${editable?`<button class="edit-icon" data-edit="${h(d.id)}" aria-label="Edit ${h(d.name)}">⋯</button>`:''}</div><div class="device-actions"><span class="pill gray device-state">${h(label)}</span><div class="controls"><button data-command="1" data-device="${h(d.id)}" aria-label="Turn ${h(d.name)} on" ${state.status.rf_enabled?'':'disabled'}>On</button><button data-command="2" data-device="${h(d.id)}" aria-label="Turn ${h(d.name)} off" ${state.status.rf_enabled?'':'disabled'}>Off</button>${Number(d.methods)&16?`<button data-command="16" data-device="${h(d.id)}" aria-label="Dim ${h(d.name)}" ${state.status.rf_enabled?'':'disabled'}>Dim…</button>`:''}</div></div></article>`;
}
function sensorCard(s,withHistory=false){
  const data=Object.fromEntries((s.data||[]).map(x=>[x.name,x.value]));
  const live=s.state_source==='local RF'&&state.status.now-s.lastUpdated<900;
  const expanded=openHistories.has(String(s.id));
  return `<article class="card sensor-card ${withHistory&&expanded?'expanded':''}" data-sensor-card="${h(s.id)}"><div class="card-top"><div class="device-icon" aria-hidden="true">⌁</div><div class="card-name"><h3>${h(sensorName(s.id))}</h3><p class="detail">${h(s.protocol)} · sensor ${h(s.sensorId)}</p></div><span class="pill ${live?'':'gray'}">${live?'Live':'Stale'}</span>${withHistory?`<button class="edit-icon" data-edit="${h(s.id)}" aria-label="Edit ${h(sensorName(s.id))}">⋯</button>`:''}</div><div class="sensor-readings"><div><span class="reading-label">Temperature</span><div class="reading">${h(data.temp??'—')}<small>°C</small></div></div><div><span class="reading-label">Humidity</span><div class="reading">${h(data.humidity??'—')}<small>%</small></div></div></div><div class="sensor-bottom"><p class="detail">Updated ${h(dateText(s.lastUpdated))}</p>${withHistory?`<button class="secondary" data-history="${h(s.id)}" aria-expanded="${expanded}">${expanded?'Hide':'Show'} history</button>`:`<button class="secondary" data-view-sensor="${h(s.id)}">History</button>`}</div>${withHistory&&expanded?historyPanel(s):''}</article>`;
}
const chartViews=new Map();
let chartGesture=null,chartPendingInspection=null;
function chartWindow(key,data){
  const saved=chartViews.get(key),full=data.until-data.from;
  if(!saved)return {from:data.from,until:data.until};
  const span=Math.min(full,saved.until-saved.from),from=Math.max(data.from,Math.min(data.until-span,saved.from));
  return {from,until:from+span};
}
function changeChartWindow(id,hours,data,from,until){
  chartPendingInspection?.cancel();
  const key=id+':'+hours,full=data.until-data.from;
  const span=Math.max(Math.min(full,Math.max(300,data.interval*2)),Math.min(full,until-from));
  from=Math.max(data.from,Math.min(data.until-span,from));
  if(span>=full-.01)chartViews.delete(key);else chartViews.set(key,{from,until:from+span});
  redrawCharts(id,hours,data);
}
function zoomChart(id,hours,data,factor,anchor){
  const view=chartWindow(id+':'+hours,data),span=view.until-view.from;
  anchor=Math.max(view.from,Math.min(view.until,anchor??(view.from+view.until)/2));
  const next=Math.max(Math.min(data.until-data.from,Math.max(300,data.interval*2)),Math.min(data.until-data.from,span*factor));
  const from=anchor-(anchor-view.from)/span*next;
  changeChartWindow(id,hours,data,from,from+next);
}
function updateChartControls(card,id,hours,data){
  const view=chartWindow(id+':'+hours,data),span=view.until-view.from,full=data.until-data.from;
  card.querySelectorAll('[data-chart-control]').forEach(button=>{
    const kind=button.dataset.chartControl;
    button.disabled=kind==='in'?span<=Math.min(full,Math.max(300,data.interval*2))+.01:
      span>=full-.01;
  });
  const label=card.querySelector('.chart-window-label');
  if(label)label.textContent=`${dateText(view.from)} – ${dateText(view.until)} · ${(full/span).toFixed(1)}×`;
}
function redrawCharts(id,hours,data){
  const card=Array.from(document.querySelectorAll('[data-sensor-card]')).find(c=>c.dataset.sensorCard===id);
  if(!card)return;
  const view=chartWindow(id+':'+hours,data);
  for(const [field,title,unit] of [['temp','Temperature','°C'],['humidity','Humidity','%']]){
    const svg=card.querySelector('[data-chart-field='+field+']');if(!svg)continue;
    const holder=document.createElement('div');holder.innerHTML=chart(data,field,title,unit,view);
    const next=holder.querySelector('svg');
    // Keep the SVG itself: pointer capture and listeners survive every pan step.
    for(const attr of next.attributes)svg.setAttribute(attr.name,attr.value);
    svg.innerHTML=next.innerHTML;
    svg.parentElement.querySelector('.chart-value').textContent=holder.querySelector('.chart-value').textContent;
  }
  updateChartControls(card,id,hours,data);
}

function chart(history,field,title,unit,view={from:history.from,until:history.until}){
  const points=history.points.filter(p=>p.time>=view.from&&p.time<=view.until&&p[field]!==null&&Number.isFinite(p[field]));
  let lo=points.length?Math.min(...points.map(p=>p[field])):0,hi=points.length?Math.max(...points.map(p=>p[field])):1;
  const pad=Math.max((hi-lo)*.12,field==='temp'?.5:1);lo-=pad;hi+=pad;
  if(field==='humidity'){lo=Math.max(0,lo);hi=Math.min(100,hi)}
  const start=view.from,end=view.until;
  const x=t=>52+(t-start)/(end-start)*570,y=v=>18+(hi-v)/(hi-lo)*150;
  let previous=null;
  const path=points.map(p=>{const move=!previous||p.time-previous.time>Math.max(900,history.interval*3);previous=p;return `${move?'M':'L'}${x(p.time).toFixed(2)},${y(p[field]).toFixed(2)}`}).join(' ');
  const ticks=[lo,(lo+hi)/2,hi].map(v=>`<line x1="52" x2="622" y1="${y(v)}" y2="${y(v)}" class="chart-grid"/><text x="44" y="${y(v)+4}" text-anchor="end">${v.toFixed(1)}</text>`).join('');
  const dates=[start,(start+end)/2,end].map((t,i)=>`<text x="${x(t)}" y="191" text-anchor="${i===0?'start':i===2?'end':'middle'}">${h(end-start<=86400?timeText(t):new Intl.DateTimeFormat('en-GB',{timeZone:state.status.timezone,day:'2-digit',month:'short'}).format(new Date(t*1000)))}</text>`).join('');
  const dots=points.length<=20?points.map(p=>`<circle cx="${x(p.time)}" cy="${y(p[field])}" r="3" class="chart-dot"/>`).join(''):'';
  return `<section class="history-chart"><h4>${title} <span>${unit}</span></h4><svg viewBox="0 0 640 204" role="img" aria-label="${title} history for ${h(history.hours)} hours" data-chart-field="${field}" data-from="${start}" data-until="${end}" data-y-min="${lo}" data-y-max="${hi}" tabindex="0"><title>${title} history</title><desc>${points.length?`${points.length} plotted readings. Range ${Math.min(...points.map(p=>p[field])).toFixed(1)} to ${Math.max(...points.map(p=>p[field])).toFixed(1)} ${unit}.`:'No readings in this time range.'}</desc>${ticks}${dates}<path d="${path}" class="chart-line ${field}"/>${dots}<g class="chart-cursor" hidden><line class="chart-cursor-line" y1="18" y2="174"/><circle class="chart-cursor-dot" r="4"/><rect class="chart-cursor-label-bg" y="177" height="23" rx="4"/><text class="chart-cursor-label" y="193" text-anchor="middle"></text></g><rect x="52" y="12" width="570" height="162" class="chart-hit"/></svg><p class="chart-value">${points.length?'Point to the graph to inspect a reading.':'No readings in this time range.'}</p></section>`;
}
function historyPanel(s){
  const id=String(s.id),hours=historyRanges.get(id)||24,key=id+':'+hours,entry=historyCache.get(key);
  const ranges=`<label class="history-range">Period<select data-history-range="${h(id)}">${[[24,'24 hours'],[168,'7 days'],[720,'30 days'],[2160,'90 days']].map(([n,t])=>`<option value="${n}" ${n===hours?'selected':''}>${t}</option>`).join('')}</select></label>`;
  let body='<p class="history-empty">Loading history…</p>';
  if(entry?.data){const d=entry.data,view=chartWindow(key,d);body='<div class="chart-controls" role="group" aria-label="Shared graph time range">'+[['in','Zoom in'],['out','Zoom out'],['reset','Reset zoom']].map(([kind,label])=>`<button type="button" class="secondary" data-chart-control="${kind}" data-chart-sensor="${h(id)}">${label}</button>`).join('')+'<span class="chart-window-label"></span></div><p class="chart-help">Double-click or double-tap to zoom in. Press and hold to zoom out. Drag to pan; scroll or pinch to zoom. Both graphs share the time range.</p>'+chart(d,'temp','Temperature','°C',view)+chart(d,'humidity','Humidity','%',view)+`<p class="field-note">${d.interval===60?'Latest reading per minute':d.interval/60+'-minute averages'} · Saved locally for 90 days · ${h(state.status.timezone)}</p>`}
  if(entry?.error)body=`<p class="form-error">${h(entry.error)}</p>`;
  if(!entry||(!entry.loading&&Date.now()-entry.loaded>60000))queueMicrotask(()=>loadHistory(id,hours));
  return `<div class="sensor-history">${ranges}${body}</div>`;
}
async function loadHistory(id,hours){
  const key=id+':'+hours,old=historyCache.get(key);
  if(old?.loading||(old&&Date.now()-old.loaded<60000))return;
  const entry={...old,loading:true};historyCache.set(key,entry);
  try{const response=await fetch('/api/sensors/'+encodeURIComponent(id)+'/history?hours='+hours);const data=await response.json();if(!response.ok)throw new Error(data.error||'Unable to load history');entry.data=data;entry.error=null}
  catch(error){entry.error=error.message}
  finally{entry.loading=false;entry.loaded=Date.now();if(tab==='sensors'&&openHistories.has(id))renderContent()}
}
function bindCharts(content){
  content.querySelectorAll('[data-chart-control]').forEach(button=>button.onclick=()=>{
    const id=button.dataset.chartSensor,hours=historyRanges.get(id)||24,data=historyCache.get(id+':'+hours)?.data;if(!data)return;
    const kind=button.dataset.chartControl;
    if(kind==='in'||kind==='out')zoomChart(id,hours,data,kind==='in'?.5:2);
    else if(kind==='reset')changeChartWindow(id,hours,data,data.from,data.until);
  });
  content.querySelectorAll('[data-chart-field]').forEach(svg=>{
    const card=svg.closest('[data-sensor-card]'),id=card.dataset.sensorCard,hours=historyRanges.get(id)||24;
    const data=historyCache.get(id+':'+hours)?.data,field=svg.dataset.chartField;if(!data)return;
    const key=id+':'+hours+':'+field;
    const points=()=>{const v=chartWindow(id+':'+hours,data);return data.points.filter(p=>p.time>=v.from&&p.time<=v.until&&p[field]!==null&&Number.isFinite(p[field]))};
    const fraction=event=>{const matrix=svg.getScreenCTM();if(!matrix)return .5;const p=new DOMPoint(event.clientX,event.clientY).matrixTransform(matrix.inverse());return Math.max(0,Math.min(1,(p.x-52)/570))};
    const at=event=>{const v=chartWindow(id+':'+hours,data);return v.from+fraction(event)*(v.until-v.from)};
    function show(t){
      const nearest=points().reduce((best,p)=>!best||Math.abs(p.time-t)<Math.abs(best.time-t)?p:best,null);
      if(!nearest)return;
      chartSelections.set(key,nearest.time);
      const view=chartWindow(id+':'+hours,data),cursor=svg.querySelector('.chart-cursor');
      const x=Math.max(52,Math.min(622,52+(nearest.time-view.from)/(view.until-view.from)*570));
      const lo=Number(svg.dataset.yMin),hi=Number(svg.dataset.yMax),y=18+(hi-nearest[field])/(hi-lo)*150;
      const text=hours===24?timeText(nearest.time):dateText(nearest.time);
      const width=hours===24?68:142,center=Math.max(52+width/2,Math.min(622-width/2,x));
      const line=cursor.querySelector('line');line.setAttribute('x1',x);line.setAttribute('x2',x);
      const dot=cursor.querySelector('circle');dot.setAttribute('cx',x);dot.setAttribute('cy',y);
      const bg=cursor.querySelector('rect');bg.setAttribute('x',center-width/2);bg.setAttribute('width',width);
      const label=cursor.querySelector('text');label.setAttribute('x',center);label.textContent=text;
      cursor.removeAttribute('hidden');
      svg.parentElement.querySelector('.chart-value').textContent=dateText(nearest.time)+' · '+nearest[field].toFixed(1)+(field==='temp'?' °C':' %');
    }
    let pointers=new Map(),gesture=null,holdTimer=null,lastTap=null,lastTouchZoom=0,inspectionTimer=null;
    function cancelInspection(){clearTimeout(inspectionTimer);inspectionTimer=null;if(chartPendingInspection?.svg===svg)chartPendingInspection=null}
    function hideInspection(){svg.querySelector('.chart-cursor').setAttribute('hidden','');chartSelections.delete(key);svg.parentElement.querySelector('.chart-value').textContent='Point to the graph or click to inspect a reading.'}
    const stopHold=()=>{clearTimeout(holdTimer);holdTimer=null};
    function startHold(event){
      holdTimer=setTimeout(()=>{
        if(!gesture||gesture.moved||pointers.size!==1||!svg.isConnected)return;
        gesture.held=true;zoomChart(id,hours,data,2,at(event));
        holdTimer=setTimeout(()=>startHold(event),350);
      },600);
    }
    function begin(event){
      if(event.pointerType==='mouse'&&event.button!==0)return;
      event.preventDefault();chartPendingInspection?.cancel();hideInspection();svg.dataset.pointerFocus='';svg.focus({preventScroll:true});
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
      try{svg.setPointerCapture(event.pointerId)}catch{}
      stopHold();
      if(pointers.size===1){gesture={view:chartWindow(id+':'+hours,data),x:event.clientX,y:event.clientY,moved:false,held:false};chartGesture=gesture;startHold(event)}
      else{
        const [a,b]=[...pointers.values()];
        gesture={view:chartWindow(id+':'+hours,data),distance:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y)),center:(a.x+b.x)/2,moved:true};
        gesture.anchor=at({clientX:gesture.center,clientY:(a.y+b.y)/2});chartGesture=gesture;
      }
    }
    function move(event){
      if(!pointers.has(event.pointerId)){if(!chartGesture&&!chartPendingInspection)show(at(event));return}
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});if(!gesture)return;
      const span=gesture.view.until-gesture.view.from;
      if(pointers.size>1){
        const [a,b]=[...pointers.values()],distance=Math.max(1,Math.hypot(a.x-b.x,a.y-b.y));
        const width=span*gesture.distance/distance,ratio=fraction({clientX:(a.x+b.x)/2,clientY:(a.y+b.y)/2});
        changeChartWindow(id,hours,data,gesture.anchor-ratio*width,gesture.anchor+(1-ratio)*width);return;
      }
      if(Math.hypot(event.clientX-gesture.x,event.clientY-gesture.y)>6){gesture.moved=true;stopHold()}
      if(gesture.moved&&!gesture.held){
        const plotWidth=svg.getBoundingClientRect().width*570/640;
        const shift=(gesture.x-event.clientX)/plotWidth*span;
        changeChartWindow(id,hours,data,gesture.view.from+shift,gesture.view.until+shift);
      }
    }
    function finish(event){
      if(!pointers.has(event.pointerId))return;
      stopHold();let doubleTap=false;
      const inspectClick=event.type==='pointerup'&&gesture&&!gesture.moved&&!gesture.held&&pointers.size===1;
      if(event.type==='pointerup'&&event.pointerType!=='mouse'&&gesture&&!gesture.moved&&!gesture.held){
        const now=Date.now();
        if(lastTap&&now-lastTap.time<350&&Math.hypot(event.clientX-lastTap.x,event.clientY-lastTap.y)<30){zoomChart(id,hours,data,.5,at(event));lastTap=null;lastTouchZoom=now;doubleTap=true}
        else lastTap={time:now,x:event.clientX,y:event.clientY};
      }
      pointers.delete(event.pointerId);
      if(pointers.size){const p=[...pointers.values()][0];gesture={view:chartWindow(id+':'+hours,data),x:p.x,y:p.y,moved:true,held:false};chartGesture=gesture}
      else{gesture=null;chartGesture=null}
      if(inspectClick&&!doubleTap){
        const time=at(event);chartPendingInspection={svg,cancel:cancelInspection};
        inspectionTimer=setTimeout(()=>{cancelInspection();if(svg.isConnected&&!chartGesture)show(time)},500);
      }
    }
    svg.addEventListener('pointerdown',begin);svg.addEventListener('pointermove',move);
    for(const name of ['pointerup','pointercancel','lostpointercapture'])svg.addEventListener(name,finish);
    svg.addEventListener('dblclick',event=>{chartPendingInspection?.cancel();hideInspection();svg.dataset.pointerFocus='';event.preventDefault();if(Date.now()-lastTouchZoom>500)zoomChart(id,hours,data,.5,at(event))});
    svg.addEventListener('contextmenu',event=>event.preventDefault());
    svg.addEventListener('wheel',event=>{svg.dataset.pointerFocus='';event.preventDefault();if(!chartGesture)zoomChart(id,hours,data,Math.exp(Math.max(-1,Math.min(1,event.deltaY*.003))),at(event))},{passive:false});
    svg.addEventListener('pointerleave',event=>{if(event.pointerType==='mouse'&&!gesture&&svg.isConnected){cancelInspection();hideInspection()}});
    svg.addEventListener('blur',()=>delete svg.dataset.pointerFocus);
    svg.addEventListener('keydown',event=>{
      chartPendingInspection?.cancel();delete svg.dataset.pointerFocus;
      if(['+','=','-','0'].includes(event.key)){event.preventDefault();if(event.key==='0')changeChartWindow(id,hours,data,data.from,data.until);else zoomChart(id,hours,data,event.key==='-'?2:.5);return}
      if(event.shiftKey&&['ArrowLeft','ArrowRight'].includes(event.key)){event.preventDefault();const v=chartWindow(id+':'+hours,data),shift=(v.until-v.from)*.4*(event.key==='ArrowLeft'?-1:1);changeChartWindow(id,hours,data,v.from+shift,v.until+shift);return}
      const samples=points();if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)||!samples.length)return;
      event.preventDefault();let index=samples.findIndex(p=>p.time===chartSelections.get(key));
      if(event.key==='Home')index=0;else if(event.key==='End')index=samples.length-1;
      else index=Math.max(0,Math.min(samples.length-1,index+(event.key==='ArrowLeft'?-1:1)));
      show(samples[index].time);
    });
    updateChartControls(card,id,hours,data);
    if(chartSelections.has(key))show(chartSelections.get(key));
  });
}
function renderContent(){
  if(chartGesture||chartPendingInspection)return;
  let items=state[tab]||[];const content=$('#content');
  const sameTab=content.dataset.tab===tab;
  const pageScroll={left:window.scrollX,top:window.scrollY};
  const contentScroll={left:content.scrollLeft,top:content.scrollTop};
  const listScroll=new Map([...content.querySelectorAll('[data-scroll-key]')].map(element=>
    [element.dataset.scrollKey,{left:element.scrollLeft,top:element.scrollTop}]));
  if(tab==='dashboard'){
    items=filtered(state.profile?state.dashboard:[],item=>item.kind==='devices'?deviceName(item.id):sensorName(item.id));
    content.innerHTML=items.length?'<div class="cards dashboard-cards">'+items.map(item=>{const record=state[item.kind].find(r=>String(r.id)===item.id);return record?(item.kind==='devices'?deviceCard(record,false):sensorCard(record)):''}).join('')+'</div>':`<div class="empty">${$('#search').value?'No matching dashboard items.':'Make this dashboard yours. Choose devices and sensors, then arrange them in your own order.'}<p><button class="primary" data-customize>Choose items</button></p></div>`;
    if(!state.profile)content.innerHTML='<div class="empty">Choose your name to open your personal Dashboard.<p><button class="primary" data-choose-profile>Choose user</button></p></div>';
  }
  else if(tab==='devices'){
    items=byName(filtered(items,d=>d.name+' '+d.protocol+' '+d.model));
    content.innerHTML='<div class="cards device-cards">'+items.map(d=>deviceCard(d)).join('')+'</div>';
  }
  else if(tab==='sensors'){
    items=filtered(byName(items),s=>sensorName(s.id));
    content.innerHTML='<div class="cards sensor-cards">'+items.map(s=>sensorCard(s,true)).join('')+'</div>';
  }
  else if(tab==='schedules'){
    items=filtered(items,s=>deviceName(s.deviceId)+' '+s.type+' '+action(s.method));
    items.sort((a,b)=>(a.localNextRun||Infinity)-(b.localNextRun||Infinity));
    const next=state.schedules.filter(s=>s.localNextRun).sort((a,b)=>a.localNextRun-b.localNextRun)[0];
    content.innerHTML=`<div class="schedule-next"><span>Next scheduled action</span><strong>${next?h(deviceName(next.deviceId)+' · '+action(next.method)+' · '+dateText(next.localNextRun)):'No active schedules'}</strong></div>`+'<div class="panel" data-scroll-key="schedules-table"><table><thead><tr><th>Active</th><th>Device / action</th><th>When</th><th>Days</th><th>Next run</th><th></th></tr></thead><tbody>'+items.map(s=>`<tr><td><button class="toggle ${on(s.active)?'on':''}" data-toggle="${h(s.id)}" aria-label="${on(s.active)?'Disable':'Enable'} schedule"></button></td><td><strong>${h(deviceName(s.deviceId))}</strong><small>${h(action(s.method))}${Number(s.method)===16?' · '+Math.round(Number(s.methodValue)/255*100)+'%':''}</small></td><td>${h(s.type==='time'?String(s.hour).padStart(2,'0')+':'+String(s.minute).padStart(2,'0'):s.type)}${s.type!=='time'&&Number(s.offset)?' '+h(s.offset)+' min':''}<small>${Number(s.randomInterval)?'Up to '+h(s.randomInterval)+' min random delay':'Exact time'}</small></td><td>${h(daysText(s.weekdays))}</td><td>${h(dateText(s.localNextRun))}</td><td><button data-edit="${h(s.id)}">Edit</button></td></tr>`).join('')+'</tbody></table></div>';
  }
  else if(tab==='events'){
    items=filtered(items,e=>e.description||e.name||'Event');content.innerHTML='<div class="cards">'+items.map(e=>`<article class="card event-card"><div class="card-top"><h3>${h(e.description||e.name||'Event')}</h3><span class="pill ${on(e.active)?'':'gray'}">${on(e.active)?(on(e.runOnce)?'Armed once':'Active'):(on(e.runOnce)&&e.runOnceTriggeredAt?'Triggered once':'Disabled')}</span><button class="edit-icon" data-edit="${h(e.id)}" aria-label="Edit event">⋯</button></div><div class="event-flow"><div class="flow-box">${h(triggerText(e.trigger?.[0]))}</div><span>→</span><div class="flow-box">${h(action(e.action?.[0]?.method))} · ${h(deviceName(e.action?.[0]?.deviceId))}</div></div><p class="detail">${e.validation_error?h(e.validation_error):e.trigger?.[0]?.type==='blockheater'?'Temperature-based heating · off '+h(e.trigger[0].offMinutes??15)+' min after departure':['sensor','device'].includes(e.trigger?.[0]?.type)?'Minimum repeat interval '+h(e.minRepeatInterval)+' seconds':'Runs on selected days'}</p>${!on(e.active)?`<div class="event-controls"><button class="primary" data-arm-event="${h(e.id)}" aria-label="Arm ${h(e.description||e.name||'event')} once">Arm once</button></div>`:''}</article>`).join('')+'</div>';
  }
  else if(tab==='activity'){
    items=filtered(state.actions,a=>deviceName(a.device)+' '+a.source+' '+a.status);content.innerHTML='<div class="panel" data-scroll-key="activity-table"><table><thead><tr><th>Time</th><th>Device / action</th><th>Source</th><th>Result</th></tr></thead><tbody>'+items.map(a=>`<tr><td>${h(dateText(a.updated))}</td><td><strong>${h(deviceName(a.device))}</strong><small>${h(action(a.method))}</small></td><td>${h(a.source==='manual'?'Manual':a.source.startsWith('schedule:')?'Schedule':'Event')}</td><td><strong class="status-${h(a.status)}">${h(a.status)}</strong><small>${h(a.message)}</small></td></tr>`).join('')+'</tbody></table></div><h3>Recent radio frames</h3><p class="muted">Recent radio observations from the local receiver.</p><div class="cards">'+state.observations.slice(0,6).map(o=>`<article class="card"><h3>${h(o.data.protocol||'Unknown protocol')}</h3><p class="detail">${h(dateText(o.received))} · ${h(o.kind)}</p><p class="data-preview">${h(Object.keys(o.data).join(' · '))}</p></article>`).join('')+'</div>';
  }
  if(!items.length&&!['activity','dashboard','schedules'].includes(tab))content.innerHTML='<div class="empty">No '+h(names[tab].toLowerCase())+' found. '+(['devices','events','sensors'].includes(tab)?'Add one to get started.':'Waiting for readings.')+'</div>';
  content.querySelectorAll('[data-choose-profile]').forEach(b=>b.onclick=openProfile);
  content.querySelectorAll('[data-customize]').forEach(b=>b.onclick=customizeDashboard);
  content.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>edit(items.find(x=>String(x.id)===b.dataset.edit)));
  content.querySelectorAll('[data-command]').forEach(b=>b.onclick=async()=>{
    let value=0;
    if(b.dataset.command==='16'){const requested=prompt('Brightness (0–100%)','100');if(requested===null)return;const n=Number(requested);if(!Number.isFinite(n)||n<0||n>100){toast('Enter a brightness from 0 to 100');return}value=Math.round(n*255/100)}
    try{await post('/api/command',{deviceId:b.dataset.device,method:Number(b.dataset.command),value});toast('Command queued; see Activity for the result')}catch(error){toast(error.message)}
  });
  content.querySelectorAll('[data-arm-event]').forEach(button=>button.onclick=async()=>{
    button.disabled=true;
    try{
      const armed=await post('/api/events/'+encodeURIComponent(button.dataset.armEvent)+'/arm-once',{});
      state.events=state.events.map(event=>String(event.id)===String(armed.id)?armed:event);
      toast('Event armed for one occurrence');renderContent();await refresh();
    }catch(error){toast(error.message);button.disabled=false;await refresh()}
  });
  content.querySelectorAll('[data-toggle]').forEach(b=>b.onclick=async()=>{const item=state.schedules.find(x=>String(x.id)===b.dataset.toggle);try{await post('/api/items/schedules',{...item,active:on(item.active)?0:1});await refresh()}catch(e){toast(e.message)}});
  content.querySelectorAll('[data-history]').forEach(b=>b.onclick=()=>{const id=b.dataset.history;if(openHistories.has(id))openHistories.delete(id);else openHistories.add(id);renderContent()});
  content.querySelectorAll('[data-view-sensor]').forEach(b=>b.onclick=()=>{openHistories.add(b.dataset.viewSensor);switchTab('sensors')});
  content.querySelectorAll('[data-history-range]').forEach(s=>s.onchange=()=>{historyRanges.set(s.dataset.historyRange,Number(s.value));renderContent()});
  bindCharts(content);
  content.dataset.tab=tab;
  if(sameTab){
    for(const element of content.querySelectorAll('[data-scroll-key]')){
      const saved=listScroll.get(element.dataset.scrollKey);
      if(saved){element.scrollLeft=saved.left;element.scrollTop=saved.top}
    }
    content.scrollLeft=contentScroll.left;content.scrollTop=contentScroll.top;
    // Restore after replacement/layout, and avoid interrupting an ongoing scroll
    // when the browser has already kept the page at the correct position.
    if(window.scrollX!==pageScroll.left||window.scrollY!==pageScroll.top)
      window.scrollTo({left:pageScroll.left,top:pageScroll.top,behavior:'instant'});
  }
}
function itemName(item){return item.kind==='devices'?deviceName(item.id):sensorName(item.id)}
function openProfile(){
  if(!state)return;profilePrompted=true;
  $('#profile-name').value=state.profile?.name||profileName;
  $('#profile-names').innerHTML=(state.profiles||[]).map(p=>`<option value="${h(p.name)}"></option>`).join('');
  $('#profile-error').textContent='';$('#profile-editor').showModal();$('#profile-name').select();
}
$('#profile').onclick=openProfile;
$('#close-profile').onclick=$('#cancel-profile').onclick=()=>$('#profile-editor').close();
$('#profile-form').onsubmit=async event=>{
  event.preventDefault();$('#save-profile').disabled=true;
  try{
    const chosen=await post('/api/profile',{name:$('#profile-name').value});
    profileName=chosen.profile.name;
    try{localStorage.setItem(profileStorageKey,profileName)}catch{}
    state.profile=chosen.profile;state.dashboard=chosen.items;
    if(!state.profiles.some(p=>p.name===profileName))state.profiles.push(chosen.profile);
    $('#profile-editor').close();switchTab('dashboard');await refresh();
  }catch(error){$('#profile-error').textContent=error.message}
  finally{$('#save-profile').disabled=false}
};
function customizeDashboard(){
  if(!state.profile){openProfile();return}
  dashboardDraftProfile=state.profile.name;dashboardDraft=structuredClone(state.dashboard||[]);
  $('#dashboard-search').value='';$('#dashboard-error').textContent='';
  $('#dashboard-editor-note').textContent='Choose devices and sensors, then arrange them in your preferred order. Saved for '+dashboardDraftProfile+' on all devices.';
  renderDashboardEditor();$('#dashboard-editor').showModal();
}
function renderDashboardEditor(){
  const active=document.activeElement,optionsTop=$('#dashboard-options').scrollTop,orderTop=$('#dashboard-order').scrollTop,optionsLeft=$('#dashboard-options').scrollLeft,orderLeft=$('#dashboard-order').scrollLeft;
  const focus=active?.matches('[data-pick-id]')?{kind:active.dataset.pickKind,id:active.dataset.pickId}:null;
  const q=$('#dashboard-search').value.toLocaleLowerCase();
  const available=['devices','sensors'].flatMap(kind=>byName(state[kind]).map(record=>({kind,id:String(record.id)})));
  $('#dashboard-options').innerHTML=available.filter(item=>itemName(item).toLocaleLowerCase().includes(q)).map(item=>`<label class="dashboard-option"><input type="checkbox" data-pick-kind="${item.kind}" data-pick-id="${h(item.id)}" ${dashboardDraft.some(x=>x.kind===item.kind&&x.id===item.id)?'checked':''}><span>${h(itemName(item))}<small>${item.kind==='devices'?'Device':'Sensor'}</small></span></label>`).join('')||'<p class="muted">No matching items.</p>';
  $('#dashboard-order').innerHTML=dashboardDraft.map((item,index)=>`<div class="order-item"><span><strong>${h(itemName(item))}</strong><small>${item.kind==='devices'?'Device':'Sensor'}</small></span><div><button type="button" class="order-button" data-move="${index}" data-step="-1" aria-label="Move ${h(itemName(item))} up" ${index===0?'disabled':''}>↑</button><button type="button" class="order-button" data-move="${index}" data-step="1" aria-label="Move ${h(itemName(item))} down" ${index===dashboardDraft.length-1?'disabled':''}>↓</button><button type="button" class="order-button" data-remove="${index}" aria-label="Remove ${h(itemName(item))}">×</button></div></div>`).join('')||'<p class="muted">Select items to start your dashboard.</p>';
  $('#dashboard-options').scrollTop=optionsTop;$('#dashboard-order').scrollTop=orderTop;
  $('#dashboard-options').scrollLeft=optionsLeft;$('#dashboard-order').scrollLeft=orderLeft;
  if(focus)$('#dashboard-options').querySelector('[data-pick-kind="'+focus.kind+'"][data-pick-id="'+CSS.escape(focus.id)+'"]')?.focus({preventScroll:true});
}
$('#dashboard-options').onchange=event=>{const input=event.target;if(!input.matches('[data-pick-id]'))return;const item={kind:input.dataset.pickKind,id:input.dataset.pickId};if(input.checked)dashboardDraft.push(item);else dashboardDraft=dashboardDraft.filter(x=>x.kind!==item.kind||x.id!==item.id);renderDashboardEditor()};
$('#dashboard-order').onclick=event=>{const b=event.target.closest('button');if(!b)return;if(b.dataset.remove!==undefined)dashboardDraft.splice(Number(b.dataset.remove),1);else if(b.dataset.move!==undefined){const from=Number(b.dataset.move),to=from+Number(b.dataset.step);if(to>=0&&to<dashboardDraft.length)[dashboardDraft[from],dashboardDraft[to]]=[dashboardDraft[to],dashboardDraft[from]]}renderDashboardEditor()};
$('#dashboard-search').oninput=renderDashboardEditor;
$('#customize').onclick=customizeDashboard;
$('#close-dashboard').onclick=$('#cancel-dashboard').onclick=()=>$('#dashboard-editor').close();
$('#dashboard-form').onsubmit=async event=>{event.preventDefault();$('#save-dashboard').disabled=true;try{const saved=await post('/api/dashboard',{items:dashboardDraft,profile:dashboardDraftProfile});if(state.profile?.name===dashboardDraftProfile)state.dashboard=saved.items;$('#dashboard-editor').close();toast('Dashboard saved');renderContent()}catch(error){$('#dashboard-error').textContent=error.message}finally{$('#save-dashboard').disabled=false}};
function daysText(value){const days=String(value||'').split(',');return days.length===7?'Every day':days.map(x=>['','Mon','Tue','Wed','Thu','Fri','Sat','Sun'][Number(x)]).join(', ')}
function triggerText(t){if(!t)return 'No trigger';if(t.type==='time')return `${String(t.hour).padStart(2,'0')}:${String(t.minute).padStart(2,'0')}`;if(t.type==='sensor')return `${sensorName(t.sensorId)} ${t.operator||'above'} ${t.value}`;if(t.type==='device')return deviceName(t.deviceId)+' '+action(t.method);if(t.type==='blockheater')return 'Block heater · '+sensorName(t.sensorId)+' · departure '+clockValue(t.hour,t.minute);return t.type}
function input(label,name,value='',type='text',extra=''){return `<label>${h(label)}<input name="${h(name)}" type="${type}" value="${h(value)}" ${extra}></label>`}
function select(label,name,options,value){return `<label>${h(label)}<select name="${h(name)}">${options.map(([v,t])=>`<option value="${h(v)}" ${String(v)===String(value)?'selected':''}>${h(t)}</option>`).join('')}</select></label>`}
function deviceSelect(name,value){return select('Device or group',name,byName(state.devices).map(d=>[d.id,d.name]),value)}
function check(label,name,value){return `<label><span><input type="checkbox" name="${h(name)}" ${on(value)?'checked':''}>${h(label)}</span></label>`}
function weekdays(value){return '<p class="field-section">Days</p><div class="days">'+['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map((name,i)=>`<label><input type="checkbox" name="day" value="${i+1}" ${String(value||'1,2,3,4,5,6,7').split(',').includes(String(i+1))?'checked':''}>${name}</label>`).join('')+'</div>'}
let eventEditor=null;
function clockValue(hour=0,minute=0){return String(hour).padStart(2,'0')+':'+String(minute).padStart(2,'0')}
function eventForm(){
  const t=editing.trigger?.[0]||{},a=editing.action?.[0]||{},conditions=editing.condition||[];
  const days=conditions.find(c=>c.type==='weekdays'),window=conditions.find(c=>c.type==='time');
  const type=t.type||'time';
  eventEditor={type,drafts:{},nonHeaterMethod:Number(a.method||1),days,window};
  const other=conditions.filter(c=>c!==days&&c!==window);
  return input('Event name','description',editing.description||editing.name||'','text','required maxlength="100"')+
    check('Event enabled','active',editing.active||0)+
    check('Run once, then disable','runOnce',editing.runOnce||0)+
    '<p class="field-note">Enable the event to arm it. Run once disables it when its next occurrence is queued; delayed actions and the heater switch-off still finish.</p>'+
    select('Trigger','triggerType',[['time','At a time'],['sunrise','At sunrise'],['sunset','At sunset'],['sensor','Sensor threshold'],['device','Device state'],['blockheater','Block heater']],type)+
    '<section id="event-trigger-fields"></section><p class="field-section">Action</p><div id="event-action-device"></div>'+
    '<div id="event-action-method">'+select('Action','method',[[1,'On'],[2,'Off'],[16,'Dim']],a.method||1)+'</div>'+
    '<div id="event-dim-fields">'+input('Dim level (0–255)','methodValue',a.methodValue??0,'number','min="0" max="255"')+'</div>'+
    '<div id="event-delay-fields">'+input('Delay (seconds)','delay',a.delay||0,'number','min="0" max="86400"')+'</div>'+
    input('RF repeats','repeats',a.repeats||1,'number','min="1" max="10"')+
    weekdays(days?.weekdays||'1,2,3,4,5,6,7')+
    check('Restrict to time window','windowEnabled',window?1:0)+
    '<div id="event-window-fields" class="row">'+input('From','from',window?clockValue(window.fromHour,window.fromMinute):'00:00','time')+
    input('Until','until',window?clockValue(window.toHour,window.toMinute):'23:59','time')+'</div>'+
    '<div id="event-repeat-fields">'+input('Minimum repeat interval (seconds)','minRepeatInterval',editing.minRepeatInterval??30,'number','min="0" max="86400"')+'</div>'+
    (other.length?'<p class="field-note">Additional saved conditions are retained: '+h(other.map(c=>c.type==='sensor'?sensorName(c.sensorId)+' '+(c.field||'temp')+' '+(c.operator||'above')+' '+c.value:c.type==='device'?deviceName(c.deviceId)+' '+action(c.method):c.type).join('; '))+'.</p>':'')+
    ((editing.trigger?.length||0)>1?'<p class="field-note">Other saved triggers: '+h(editing.trigger.slice(1).map(triggerText).join('; '))+'. These remain unchanged.</p>':'')+
    ((editing.action?.length||0)>1?'<p class="field-note">Other saved actions: '+h(editing.action.slice(1).map(x=>deviceName(x.deviceId)+' '+action(x.method)).join('; '))+'. These remain unchanged.</p>':'');
}
function eventTriggerValues(type){
  if(eventEditor.drafts[type])return eventEditor.drafts[type];
  const original=editing.trigger?.[0]||{},t=original.type===type?original:{};
  const defaults=state.blockheaterDefaults||{bands:[{minTemp:10,minutes:0},{minTemp:5,minutes:30},{minTemp:0,minutes:45},{minTemp:-5,minutes:60},{minTemp:-10,minutes:90},{minTemp:-15,minutes:120},{minTemp:null,minutes:150}],offMinutes:15};
  const bands=t.bands||defaults.bands;
  const values={triggerTime:clockValue(t.hour,t.minute),departureTime:clockValue(t.hour??7,t.minute??45),offset:t.offset??0,
    sensorId:t.sensorId||'',field:t.field||'temp',operator:t.operator||'above',threshold:t.value??0,
    triggerDevice:t.deviceId||'',triggerMethod:t.method||1,offMinutes:t.offMinutes??defaults.offMinutes,bandCount:bands.length};
  bands.forEach((b,i)=>{values['bandTemp'+i]=b.minTemp;values['bandMinutes'+i]=b.minutes});return values;
}
function renderEventTrigger(){
  const type=eventEditor.type,v=eventTriggerValues(type);let html='';
  if(type==='time')html=input('Time','triggerTime',v.triggerTime,'time','required');
  else if(['sunrise','sunset'].includes(type))html=input('Offset (minutes)','offset',v.offset,'number','min="-1440" max="1440" required')+'<p class="field-note">Negative values run before '+h(type)+'; positive values run after it.</p>';
  else if(type==='device')html=deviceSelect('triggerDevice',v.triggerDevice)+select('Trigger device state','triggerMethod',[[1,'On'],[2,'Off']],v.triggerMethod);
  else if(type==='sensor')html=select('Sensor','sensorId',byName(state.sensors).map(s=>[s.id,sensorName(s.id)]),v.sensorId)+
    select('Reading','field',[['temp','Temperature °C'],['humidity','Humidity %']],v.field)+
    select('Comparison','operator',[['above','Above'],['below','Below'],['equals','Equals']],v.operator)+
    input('Threshold','threshold',v.threshold,'number','step="0.1" required');
  else if(type==='blockheater'){
    const sensors=byName(state.sensors).filter(s=>s.protocol==='fineoffset'||(s.data||[]).some(r=>r.name==='temp')||String(s.id)===String(v.sensorId));
    html=select('Temperature sensor','sensorId',sensors.map(s=>[s.id,sensorName(s.id)]),v.sensorId)+
      input('Departure time','departureTime',v.departureTime,'time','required')+
      input('Switch off after departure (minutes)','offMinutes',v.offMinutes,'number','min="0" max="1440" required')+
      '<p class="field-section">Heating time by temperature</p><input type="hidden" name="bandCount" value="'+h(v.bandCount)+'">'+
      '<div class="heating-table"><table><thead><tr><th>Temperature °C</th><th>Heating minutes</th></tr></thead><tbody>'+Array.from({length:Number(v.bandCount)},(_,i)=>
        '<tr><td>'+(i===0?'Above ':i===Number(v.bandCount)-1?'Below ':'')+
        (i===Number(v.bandCount)-1?'<span data-band-upper="'+i+'"></span>':`<input name="bandTemp${i}" aria-label="Temperature boundary ${i+1}" type="number" min="-100" max="100" step="0.1" required value="${h(v['bandTemp'+i])}">`)+
        (i>0&&i<Number(v.bandCount)-1?' to <span data-band-upper="'+i+'"></span>':'')+
        '</td><td><input name="bandMinutes'+i+'" aria-label="Heating minutes for band '+(i+1)+'" type="number" min="0" max="1440" required value="'+h(v['bandMinutes'+i])+'"></td></tr>').join('')+
      '</tbody></table></div><p class="field-note">Use 0 minutes for no heating. At a shared boundary the warmer range applies; exactly the highest boundary uses the next range. Only fresh local temperature readings start heating. A started cycle still switches off if automations are paused or this event is changed.</p>';
  }
  $('#event-trigger-fields').innerHTML=html;
  $('#event-trigger-fields').querySelectorAll('[name^=bandTemp]').forEach(input=>input.oninput=updateBandLabels);
  if(type==='blockheater')updateBandLabels();
  if(type==='sensor'){
    const update=()=>{
      const chosen=$('#event-trigger-fields [name=sensorId]').value,sensor=state.sensors.find(s=>String(s.id)===chosen);
      const current=$('#event-trigger-fields [name=field]').value;
      const fields=(sensor?.data||[]).map(r=>r.name);
      const options=[['temp','Temperature °C'],['humidity','Humidity %']].filter(([key])=>!fields.length||fields.includes(key)||(key===v.field&&String(chosen)===String(v.sensorId)));
      $('#event-trigger-fields [name=field]').innerHTML=options.map(([key,title])=>`<option value="${key}" ${key===current?'selected':''}>${title}</option>`).join('');
    };
    $('#event-trigger-fields [name=sensorId]').onchange=update;update();
  }
}
function updateBandLabels(){
  $('#event-trigger-fields').querySelectorAll('[data-band-upper]').forEach(label=>{
    label.textContent=$('#event-trigger-fields [name=bandTemp'+(Number(label.dataset.bandUpper)-1)+']')?.value||'—';
  });
}
function updateEventAction(){
  const block=eventEditor.type==='blockheater',methodInput=$('#edit-form [name=method]');
  if(block){if(!$('#event-action-method').hidden)eventEditor.nonHeaterMethod=Number(methodInput.value);methodInput.value='1'}
  else if($('#event-action-method').hidden)methodInput.value=String(eventEditor.nonHeaterMethod||1);
  const method=Number(methodInput.value),previous=$('#edit-form [name=actionDevice]')?.value||editing.action?.[0]?.deviceId||'';
  const options=byName(state.devices).filter(d=>(Number(d.methods||3)&method)&&(!block||(Number(d.methods||3)&2))).map(d=>[d.id,d.name]);
  if(previous&&!options.some(([id])=>String(id)===String(previous)))options.unshift([previous,deviceName(previous)+' · choose a compatible device']);
  $('#event-action-device').innerHTML=select(block?'Heater device or group':'Device or group','actionDevice',options,previous);
  $('#event-action-method').hidden=block;$('#event-delay-fields').hidden=block;$('#event-dim-fields').hidden=block||method!==16;
  $('#event-repeat-fields').hidden=!['sensor','device'].includes(eventEditor.type);
  $('#event-window-fields').hidden=!$('#edit-form [name=windowEnabled]').checked;
  for(const id of ['event-action-method','event-delay-fields','event-dim-fields','event-repeat-fields','event-window-fields']){
    const section=$('#'+id);section.querySelectorAll('input,select').forEach(input=>input.disabled=section.hidden);
  }
}
function setupEventEditor(){
  renderEventTrigger();updateEventAction();
  $('#edit-form [name=triggerType]').onchange=event=>{
    eventEditor.drafts[eventEditor.type]=Object.fromEntries([...$('#event-trigger-fields').querySelectorAll('[name]')].map(input=>[input.name,input.value]));
    eventEditor.type=event.target.value;renderEventTrigger();updateEventAction();
  };
  $('#edit-form [name=method]').onchange=()=>{eventEditor.nonHeaterMethod=Number($('#edit-form [name=method]').value);updateEventAction()};
  $('#edit-form [name=windowEnabled]').onchange=updateEventAction;
}
function eventValue(fd){
  const get=name=>fd.get(name),number=name=>Number(get(name)),yes=name=>fd.has(name),type=get('triggerType');
  const parseClock=name=>{const value=String(get(name)||'');if(!/^\d{2}:\d{2}$/.test(value))throw new Error('Choose a time');return value.split(':').map(Number)};
  let trigger={...(editing.trigger?.[0]?.type===type?editing.trigger[0]:{}),type};
  if(type==='time'){const [hour,minute]=parseClock('triggerTime');Object.assign(trigger,{hour,minute})}
  if(['sunrise','sunset'].includes(type))trigger.offset=number('offset');
  if(type==='sensor')Object.assign(trigger,{sensorId:get('sensorId'),field:get('field'),operator:get('operator'),value:number('threshold')});
  if(type==='device')Object.assign(trigger,{deviceId:get('triggerDevice'),method:number('triggerMethod')});
  if(type==='blockheater'){
    const [hour,minute]=parseClock('departureTime'),count=number('bandCount');
    Object.assign(trigger,{hour,minute,sensorId:get('sensorId'),offMinutes:number('offMinutes'),bands:Array.from({length:count},(_,i)=>({minTemp:i===count-1?null:number('bandTemp'+i),minutes:number('bandMinutes'+i)}))});
  }
  const selectedDays=fd.getAll('day').join(',');if(!selectedDays)throw new Error('Select at least one day');
  const {days,window}=eventEditor,original=editing.condition||[];
  const condition=original.filter(c=>c!==days&&c!==window).map(c=>({...c}));
  const group=days?.group||window?.group||original[0]?.group||'local';
  if(days||selectedDays!=='1,2,3,4,5,6,7')condition.push({...days,type:'weekdays',weekdays:selectedDays,group:days?.group||group});
  if(yes('windowEnabled')){const [fromHour,fromMinute]=parseClock('from'),[toHour,toMinute]=parseClock('until');condition.push({...window,type:'time',fromHour,fromMinute,toHour,toMinute,group:window?.group||group})}
  const action={...(editing.action?.[0]||{}),type:'device',deviceId:get('actionDevice'),method:type==='blockheater'?1:number('method'),
    methodValue:type==='blockheater'?0:number('methodValue'),delay:type==='blockheater'?0:number('delay'),repeats:number('repeats')};
  const value={...editing,description:get('description'),active:yes('active')?1:0,runOnce:yes('runOnce')?1:0,
    minRepeatInterval:['sensor','device'].includes(type)?number('minRepeatInterval'):(editing.minRepeatInterval??30),
    trigger:[trigger,...(editing.trigger||[]).slice(1)],condition,action:[action,...(editing.action||[]).slice(1)]};
  delete value.validation_error;return value;
}
function edit(record){editing=record?structuredClone(record):{};$('#editor-title').textContent=(record?'Edit ':'Add ')+({devices:record?.protocol==='group'?'group':'device',schedules:'schedule',events:'event',sensors:'sensor'}[tab]||'record');$('#form-error').textContent='';$('#delete').hidden=!record;let form='';if(tab==='devices'){let params=Object.fromEntries((editing.parameter||[]).map(p=>[p.name,p.value]));form=input('Name','name',editing.name)+select('Protocol','protocol',[['arctech','Arctech / Nexa'],['comen','Comen / Proove'],['group','Group']],editing.protocol||'arctech')+input('Model','model',editing.model||'selflearning-switch:nexa')+'<div class="row">'+input('House code','house',params.house||'')+input('Unit code','unit',params.unit||'')+'</div>'+check('Supports dimming','dimmable',Number(editing.methods)&16?1:0)+'<p class="field-section">Group members</p><label>Select members<select name="members" multiple size="6">'+byName(state.devices).filter(d=>d.id!==editing.id).map(d=>`<option value="${h(d.id)}" ${String(editing.devices||'').split(',').includes(String(d.id))?'selected':''}>${h(d.name)}</option>`).join('')+'</select></label><p class="field-note">RF codes are retained locally. Physical control requires transmit-capable firmware.</p>'}
if(tab==='sensors'){
  const protocols=[['fineoffset','Fine Offset']];
  if(editing.protocol&&editing.protocol!=='fineoffset')protocols.push([editing.protocol,editing.protocol+' (stored)']);
  form=input('Name','name',editing.name||(editing.id?sensorName(editing.id):''),'text','required maxlength="100"')+
    select('Protocol','protocol',protocols,editing.protocol||'fineoffset')+
    input('RF sensor ID','sensorId',editing.sensorId??'','text','required inputmode="numeric" maxlength="80"')+
    '<p class="field-note">Fine Offset IDs are numbers from 0 to 255. Editing keeps history and automation links; changing the RF ID waits for fresh readings.</p>'+
    '<button type="button" class="secondary" id="learn-sensor" aria-expanded="false" aria-controls="sensor-learning">Learn sensor</button>'+
    '<section id="sensor-learning" class="sensor-learning" hidden><p class="field-note">Recent sensors heard in the last 5 minutes. Compare the readings with your sensor’s display, or gently warm it to identify it. After a battery change, look for an unassigned ID. Select it, then Save. Never choose by signal timing alone.</p><p id="sensor-learning-status" class="field-note" role="status">Listening…</p><div id="sensor-learning-list" class="sensor-learning-list"></div><p id="sensor-learning-choice" class="field-note" role="status"></p></section>';
}
if(tab==='schedules'){form=check('Schedule enabled','active',editing.active??1)+deviceSelect('deviceId',editing.deviceId)+select('Action','method',[[1,'On'],[2,'Off'],[16,'Dim']],editing.method||1)+input('Dim level (0–255)','methodValue',editing.methodValue||0,'number','min="0" max="255"')+select('Time reference','type',[['time','Time of day'],['sunrise','Sunrise'],['sunset','Sunset']],editing.type||'time')+'<div class="row">'+input('Hour','hour',editing.hour||0,'number','min="0" max="23"')+input('Minute','minute',editing.minute||0,'number','min="0" max="59"')+'</div><div class="row">'+input('Offset (minutes)','offset',editing.offset||0,'number','min="-1440" max="1440"')+input('Random delay (minutes)','randomInterval',editing.randomInterval||0,'number','min="0" max="1440"')+'</div>'+weekdays(editing.weekdays)+'<p class="field-section">Delivery settings</p><div class="row">'+input('RF repeats','reps',editing.reps||1,'number','min="1" max="10"')+input('Offline retries','retries',editing.retries??3,'number','min="0" max="10"')+'</div>'+input('Retry interval (minutes)','retryInterval',editing.retryInterval||5,'number','min="1" max="1440"')+'<p class="field-note">Times use '+h(state.status.timezone)+'. Randomization adds a stable delay between zero and the selected interval.</p>'}
if(tab==='events')form=eventForm();
stopSensorLearning();$('#form-fields').innerHTML=form;if(tab==='events')setupEventEditor();if(tab==='sensors')setupSensorLearning();$('#editor').showModal()}
$('#edit-form').onsubmit=async event=>{event.preventDefault();const fd=new FormData(event.target),get=n=>fd.get(n),yes=n=>fd.has(n),number=n=>Number(get(n));let value={...editing};try{if(tab==='sensors'){value={...(editing.id?{id:editing.id}:{}),name:get('name'),protocol:get('protocol'),sensorId:get('sensorId')}}if(tab==='devices'){const parameters=(editing.parameter||[]).filter(p=>!['house','unit'].includes(p.name));for(const name of ['house','unit'])if(get(name))parameters.push({name,value:get(name)});value={...value,name:get('name'),protocol:get('protocol'),model:get('model'),methods:yes('dimmable')?'19':'3',parameter:parameters,devices:fd.getAll('members').join(',')}}if(tab==='schedules'){for(const n of ['deviceId','type'])value[n]=get(n);for(const n of ['method','methodValue','hour','minute','offset','randomInterval','retries','retryInterval','reps'])value[n]=number(n);value.active=yes('active')?1:0;value.weekdays=fd.getAll('day').join(',');if(!value.weekdays)throw new Error('Select at least one day')}if(tab==='events')value=eventValue(fd);await post('/api/items/'+tab,value);$('#editor').close();toast('Saved locally');await refresh()}catch(error){$('#form-error').textContent=error.message}};
$('#delete').onclick=async()=>{if(!confirm(tab==='sensors'?"Delete this sensor and its recorded history? It will be removed from everyone's Dashboard.":'Delete this '+tab.slice(0,-1)+'?'))return;try{await post('/api/delete/'+tab+'/'+encodeURIComponent(editing.id),{});$('#editor').close();toast('Deleted locally');await refresh()}catch(e){$('#form-error').textContent=e.message}};
$('#pause').onclick=async()=>{try{await post('/api/settings',{scheduler_enabled:!state.status.scheduler_enabled});await refresh()}catch(e){toast(e.message)}};
$('#add').onclick=()=>edit(null);$('#close-editor').onclick=$('#cancel').onclick=()=>$('#editor').close();$('#search').oninput=()=>state&&renderContent();document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{switchTab(b.dataset.tab)});refresh();setInterval(refresh,5000);

$('#editor').addEventListener('close',stopSensorLearning);
setInterval(refreshSensorLearning,5000);
