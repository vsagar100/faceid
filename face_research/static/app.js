'use strict';
const $ = id => document.getElementById(id);
const token = new URLSearchParams(location.hash.slice(1)).get('token') || '';
history.replaceState(null, '', location.pathname);
let stream = null, running = false, timer = null, inFlight = null, sequence = 0;
const capture = document.createElement('canvas');
const message = (text, error=false) => { $('message').textContent=text; $('message').className=error?'error':''; };
async function api(path, options={}) {
  const response = await fetch(path, {...options, headers:{'X-Research-Token':token,...options.headers}});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'Request rejected; check the input.');
  return data;
}
function node(tag, text, className) {
  const el=document.createElement(tag); if(text!==undefined) el.textContent=text;
  if(className) el.className=className; return el;
}
async function refresh() {
  const status=await api('/api/status');
  $('count').textContent=`${status.participants.length} ENROLLED`;
  const list=$('gallery'); list.replaceChildren();
  for(const participant of status.participants) {
    const item=node('li',participant), button=node('button','Delete');
    button.onclick=async()=>{try{await api(`/api/participants/${participant}`,{method:'DELETE'});await refresh();message(`${participant} deleted. Active evidence cleared.`);}catch(e){message(e.message,true);}};
    item.append(button);list.append(item);
  }
  renderReviews(status.pending);
}
let pendingSignature='';
function renderReviews(events) {
  const signature=events.map(e=>e.id).join(',');
  if(signature===pendingSignature && $('reviews').children.length) return;
  pendingSignature=signature; const container=$('reviews'); container.replaceChildren();
  if(!events.length){container.append(node('p','No pending candidates.'));return;}
  for(const event of events) {
    const card=node('article',undefined,'candidate'), image=node('img');
    image.src=`data:image/jpeg;base64,${event.evidence}`;image.alt='Transient probe evidence';
    card.append(image,node('h3',event.participant),node('p',`Track ${event.track} · ${event.samples} observations · cosine ${event.score.toFixed(3)}`));
    const actions=node('div',undefined,'actions');
    for(const action of ['confirm','reject','uncertain']) {
      const button=node('button',action==='confirm'?'Confirm demo alert':action==='reject'?'Reject':'Unsure',action!=='confirm'?'secondary':'');
      button.onclick=async()=>{button.disabled=true;try{const result=await api(`/api/review/${event.id}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})});message(result.result==='demonstrative_alert'?'Reviewer-confirmed demonstrative alert recorded.':result.result==='uncertain'?'Review recorded as uncertain. No alert generated.':'Candidate rejected.');await refresh();}catch(e){message(e.message,true);button.disabled=false;}};
      actions.append(button);
    }
    card.append(actions); container.append(card);
  }
}
function paint(result) {
  const canvas=$('overlay');canvas.width=result.width;canvas.height=result.height;
  const context=canvas.getContext('2d');context.font='14px system-ui';context.lineWidth=2;
  for(const face of result.faces) {
    const [x,y,w,h]=face.box;
    context.strokeStyle=face.status==='candidate'?'#a7e491':'#f1cb81';context.strokeRect(x,y,w,h);
    const label=`#${face.track} ${face.participant||face.status.replaceAll('_',' ')}`;
    context.fillStyle='#10231ecc';context.fillRect(x,Math.max(0,y-24),Math.min(320,label.length*8),24);
    context.fillStyle='white';context.fillText(label,x+4,Math.max(17,y-7));
  }
  $('faces').textContent=result.faces.length;$('latency').textContent=result.processing_ms;$('p95').textContent=result.processing_p95_ms;
  renderReviews(result.pending);
}
async function tick(epoch) {
  if(!running || epoch!==sequence) return;
  try {
    const video=$('video');
    if(video.readyState<2){timer=setTimeout(()=>tick(epoch),200);return;}
    const ratio=Math.min(1,640/video.videoWidth,480/video.videoHeight);
    capture.width=Math.round(video.videoWidth*ratio);capture.height=Math.round(video.videoHeight*ratio);
    capture.getContext('2d').drawImage(video,0,0,capture.width,capture.height);
    const jpeg=await new Promise(resolve=>capture.toBlob(resolve,'image/jpeg',.85));
    if(!running || epoch!==sequence) return;
    inFlight=api('/api/frame',{method:'POST',headers:{'Content-Type':'image/jpeg'},body:jpeg});
    const result=await inFlight;inFlight=null;
    if(running && epoch===sequence) paint(result);
  }catch(e){message(e.message,true);await stop();return;}
  if(running && epoch===sequence) timer=setTimeout(()=>tick(epoch),250);
}
async function stop() {
  running=false;sequence++;clearTimeout(timer);
  if(stream)stream.getTracks().forEach(track=>track.stop());stream=null;
  $('video').srcObject=null;$('placeholder').hidden=false;$('state').textContent='OFFLINE';
  $('stop').disabled=true;$('start').disabled=false;$('enroll').disabled=true;
  if(inFlight){try{await inFlight;}catch{} inFlight=null;}
  try{await api('/api/reset',{method:'POST'});await refresh();}catch(e){message(e.message,true);}
  const overlay=$('overlay');overlay.getContext('2d').clearRect(0,0,overlay.width,overlay.height);
  capture.width=0;capture.height=0;
}
$('start').onclick=async()=>{
  $('start').disabled=true;
  try {
    stream=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480}},audio:false});
    $('video').srcObject=stream;await $('video').play();
    stream.getVideoTracks().forEach(track=>track.addEventListener('ended',()=>{if(running){stop().then(()=>message('Camera connection ended. Session cleared.',true));}}));
    running=true;sequence++;$('placeholder').hidden=true;$('state').textContent='CAMERA ACTIVE';
    $('stop').disabled=false;$('enroll').disabled=false;message('Camera active. Position one consenting participant in good light.');tick(sequence);
  }catch(e){if(stream)stream.getTracks().forEach(track=>track.stop());stream=null;message(`Camera unavailable: ${e.message}. Check browser camera permission.`,true);$('start').disabled=false;}
};
$('stop').onclick=async()=>{await stop();message('Camera stopped. Transient session evidence cleared.');};
$('enroll').onclick=async()=>{
  $('enroll').disabled=true;
  try{const participant=$('participant').value;await api('/api/enroll',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({participant,consent:$('consent').checked})});$('consent').checked=false;await refresh();message(`${participant} enrolled. Use a separate session for evaluation.`);}catch(e){message(e.message,true);}finally{$('enroll').disabled=!running;}
};
window.addEventListener('pagehide',()=>{running=false;if(stream)stream.getTracks().forEach(track=>track.stop());
  if(token)fetch('/api/reset',{method:'POST',headers:{'X-Research-Token':token},keepalive:true}).catch(()=>{});
});
if(token)refresh().then(()=>{$('start').disabled=false;message('Local engine connected. Start the camera when the participant is ready.');}).catch(e=>message(e.message,true));
