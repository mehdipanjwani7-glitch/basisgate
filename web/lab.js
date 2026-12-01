const $ = id => document.getElementById(id);
const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data, position = 0;
const sourceLabels = {'delivery-note':'Private delivery note','returns-note':'Private returns note','published-handbook':'Published handbook'};
const costs = {'delivery-note':2,'returns-note':2,'published-handbook':3};
function draw() {
  const frame = data.frames[position], chosen = frame.fresh_context.sources;
  $('phases').innerHTML = data.frames.map((f,n) => `<button aria-pressed="${n === position}" data-stage="${n}"><small>0${n+1}</small>${escape(f.title)}</button>`).join('');
  $('evidence').innerHTML = Object.entries(sourceLabels).map(([id,label]) => `<div class="evidence-card ${frame.source_state[id]?'':'off'} ${chosen.includes(id)?'selected':''}"><strong>${escape(label)}</strong><small>Configured cost ${costs[id]}</small><span class="tag">${frame.source_state[id]?'AVAILABLE':'WITHDRAWN'}</span></div>`).join('');
  $('phase-title').textContent = frame.title;
  $('phase-description').textContent = frame.description;
  $('step-count').textContent = `STAGE ${position+1} / ${data.frames.length}`;
  $('choice').classList.toggle('blocked', !frame.fresh_context.allowed);
  $('choice').innerHTML = frame.fresh_context.allowed ? `<b>${frame.fresh_context.cost}</b> joint cost · ${chosen.length} selected evidence source${chosen.length===1?'':'s'}` : 'No authorised complete basis. No context is returned.';
  $('old-ticket').classList.toggle('blocked', !frame.old_ticket.allowed);
  $('old-ticket').innerHTML = `<span>ORIGINAL ADMITTED TICKET</span><strong>${frame.old_ticket.allowed?'Current basis accepted':'Release blocked'}</strong><small>${escape(frame.old_ticket.reason)}</small>`;
  $('fresh-context').classList.toggle('blocked', !frame.fresh_context.allowed);
  $('fresh-context').innerHTML = `<span>A FRESH CONTEXT REQUEST</span><strong>${frame.fresh_context.allowed?'Independent support available':'Context withheld'}</strong><small>${escape(frame.fresh_context.allowed?chosen.map(id=>sourceLabels[id]).join(' + '):frame.fresh_context.reason)}</small>`;
  $('previous').disabled = position===0;
  $('next').disabled = position===data.frames.length-1;
}
try {
  const response = await fetch('./data.json');
  if (!response.ok) throw new Error('Recorded engine data could not be loaded.');
  data = await response.json();
  $('tests').textContent = `${data.test_count} automated tests · recorded Python execution`;
  const db = data.benchmark.sqlite;
  $('latency').innerHTML = `${db.warm_prepare_p50_ms.toFixed(2)}<span> ms</span>`;
  $('latency-tail').innerHTML = `p95 ${db.warm_prepare_p95_ms.toFixed(2)} ms · cold ${db.cold_prepare_ms.toFixed(2)} ms`;
  $('numbers').textContent = JSON.stringify(data.benchmark,null,2);
  $('fingerprint').textContent = `Engine SHA-256 ${data.engine_sha256}`;
  $('phases').onclick = event => {const button=event.target.closest('[data-stage]');if(button){position=Number(button.dataset.stage);draw();$('phases').querySelector(`[data-stage="${position}"]`).focus({preventScroll:true});}};
  $('previous').onclick=()=>{position--;draw();};
  $('next').onclick=()=>{position++;draw();};
  draw();
} catch(error) {
  $('tests').textContent = 'Recorded results unavailable.';
  $('load-error').hidden = false;
  $('load-error').textContent = error.message;
}
