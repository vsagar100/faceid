'use strict';

const $ = id => document.getElementById(id);
const state = {
  token: new URLSearchParams(location.hash.slice(1)).get('token') || sessionStorage.getItem('faceid.session') || '',
  connected: false, mode: 'camera', running: false, busy: false, epoch: 0, stream: null,
  framePromise: null, timer: null, status: null, last: null, imageBlob: null,
  imageURL: null, imageName: '', mirror: false, view: 'workspace', deleteId: null,
};
const capture = document.createElement('canvas');
let toastTimer, refreshPromise, participantSignature = '', reviewSignature = '', activitySignature = '';
history.replaceState(null, '', location.pathname + location.search);

function el(tag, text, className) {
  const value = document.createElement(tag);
  if (text !== undefined) value.textContent = text;
  if (className) value.className = className;
  return value;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#i-${name}`); svg.append(use); svg.setAttribute('aria-hidden', 'true');
  return svg;
}
function button(text, name, className = 'button secondary') {
  const value = el('button', undefined, className);
  if (name) value.append(icon(name)); value.append(document.createTextNode(text));
  return value;
}
function toast(text, error = false) {
  clearTimeout(toastTimer);
  const value = el('div', undefined, `toast${error ? ' error' : ''}`);
  value.append(icon(error ? 'help' : 'check'), el('span', text)); $('toasts').replaceChildren(value);
  toastTimer = setTimeout(() => $('toasts').replaceChildren(), 6500);
}
function banner(text) { $('banner-message').textContent = text; $('banner').hidden = false; }
function modal(id) { if (!$(id).open) $(id).showModal(); }
function closeModal(id) { if ($(id).open) $(id).close(); }
function date(value, short = false) {
  const parsed = new Date(value);
  return short ? parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : parsed.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
}
function setConnection(connected) {
  state.connected = connected;
  $('connection-dot').classList.toggle('offline', !connected);
  $('connection-label').textContent = connected ? 'Local engine connected' : 'Connect local engine';
  controls();
}
async function api(path, options = {}, binary = false) {
  let response;
  try {
    response = await fetch(path, { ...options, signal: AbortSignal.timeout(30000),
      headers: { 'X-Research-Token': state.token, ...options.headers } });
  } catch (error) {
    throw new Error(error.name === 'TimeoutError' ? 'The local engine took too long. Stop capture and try again.'
      : 'Cannot reach the local engine. Check that the launcher is still running.');
  }
  if (response.status === 401) {
    setConnection(false); sessionStorage.removeItem('faceid.session');
  }
  if (response.ok && binary) return response.blob();
  let value;
  try { value = await response.json(); } catch { throw new Error('The engine returned an unexpected response. Please restart it.'); }
  if (!response.ok) {
    const message = typeof value.detail === 'string' ? value.detail : 'Check the input and try again.';
    const correlation = value.request_id || response.headers.get('X-Request-ID');
    const error = new Error(response.status >= 500 && correlation ? `${message} Request ID: ${correlation}` : message);
    error.status = response.status; throw error;
  }
  return value;
}
function controls() {
  const unavailable = !state.connected || state.busy;
  $('capture-primary').disabled = unavailable;
  $('stage-start').disabled = unavailable;
  $('stage-upload').disabled = unavailable;
  $('capture-stop').disabled = !state.running || state.busy;
  $('capture-stop').hidden = state.mode !== 'camera' || !state.running;
  $('camera-select').disabled = state.busy;
  $('analyze-again').disabled = unavailable || !state.imageBlob;
  $('clear-capture').disabled = unavailable;
  $('mirror-toggle').disabled = state.mode !== 'camera';
  $('capture-primary').hidden = state.running;
  $('capture-primary').replaceChildren(icon(state.mode === 'camera' ? 'camera' : 'image'),
    el('span', state.busy ? 'Working…' : state.mode === 'camera' ? 'Start camera' : 'Choose image'));
  $('analyze-again').hidden = state.mode !== 'image' || !state.imageBlob;
  $('enroll-open').disabled = unavailable || !state.status?.readiness?.ready || !!state.status?.experiment?.active;
  $('enroll-add-view').disabled = $('enroll-open').disabled || !state.status?.participants?.length;
  $('export-button').disabled = unavailable;
}
function setBusy(value) { state.busy = value; controls(); }
function view(name) {
  state.view = name;
  for (const value of ['workspace', 'participants', 'reports', 'diagnostics', 'activity']) {
    $(`view-${value}`).hidden = value !== name;
    const nav = document.querySelector(`[data-view="${value}"]`);
    nav.classList.toggle('active', value === name);
    if (value === name) nav.setAttribute('aria-current', 'page'); else nav.removeAttribute('aria-current');
  }
  $('breadcrumb-page').textContent = name === 'diagnostics' ? 'Diagnostics & tests' : name === 'reports' ? 'Reviews & reports' : name[0].toUpperCase() + name.slice(1);
  $('main').focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: 'instant' });
  if (name === 'participants') renderParticipants(true);
  if (name === 'activity') renderActivity(true);
  if (name === 'diagnostics') loadDiagnostics().catch(error => toast(error.message,true));
  if (name === 'reports') loadReports().catch(error => toast(error.message, true));
}
function drawLatency(values) {
  const canvas = $('latency-chart'), ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (values.length < 2) return;
  const samples = values.slice(-22), high = Math.max(...samples, 1), low = Math.min(...samples);
  ctx.beginPath(); ctx.lineWidth = 1.5; ctx.strokeStyle = '#b4c49e';
  samples.forEach((value, index) => {
    const x = index / (samples.length - 1) * 94 + 3;
    const y = 31 - (value - low) / Math.max(high - low, 1) * 22;
    if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}
function renderMetrics() {
  const data = state.status, summary = data?.summary || {};
  const pending = data?.pending?.length || 0, count = data?.participants?.length || 0;
  $('metric-participants').textContent = count; $('nav-participants').textContent = count;
  $('metric-frames').textContent = summary.processed || 0;
  $('metric-latency').textContent = summary.processing_p50_ms ?? '—';
  $('nav-reports').textContent = pending; $('reports-pending-count').textContent = pending;
  $('metric-pending').textContent = pending; $('review-count').textContent = pending;
  $('notification-count').hidden = !pending; $('notification-count').textContent = pending;
  $('review-metric-note').textContent = pending ? 'Your decision makes the difference' : 'All clear for now';
  $('activity-reviewed').textContent = summary.reviewed || 0;
  $('activity-confirmed').textContent = summary.confirmed || 0;
  $('activity-p95').textContent = summary.processing_p95_ms ?? '—';
  drawLatency(summary.latency_history || []);
  $('next-title').textContent = count ? 'Your gallery is taking shape.' : 'Make your first connection.';
  $('next-description').textContent = count
    ? `${count} consenting participant${count === 1 ? '' : 's'} enrolled. Use a separate capture to test, then compare candidate evidence in the review queue.`
    : 'Add a participant to start testing candidate matches. People outside your gallery can remain unknown.';
  $('next-action').replaceChildren(document.createTextNode(count ? 'Explore your participants' : 'How enrollment works'), icon('arrow'));
}
function qualityCheck(name, passed, text, waiting) {
  const item = document.querySelector(`[data-check="${name}"]`);
  item.classList.toggle('pass', !waiting && passed);
  item.classList.toggle('warn', !waiting && !passed);
  item.querySelector('.check-mark').textContent = waiting ? '○' : passed ? '✓' : '·';
  item.querySelector('small').textContent = waiting ? 'Waiting' : text;
}
function renderAssistant() {
  const readiness = state.status?.readiness, faces = readiness?.faces || [];
  const face = faces.length === 1 ? faces[0] : null;
  const needed = readiness?.source === 'image' || state.mode === 'image' ? 1 : 3;
  const samples = Math.min(face?.samples || 0, needed), waiting = !faces.length;
  const reasons = face?.quality?.reasons || [];
  qualityCheck('face', faces.length === 1, faces.length === 1 ? 'Clear' : `${faces.length} faces`, waiting);
  qualityCheck('lighting', !!face && !reasons.includes('lighting'), !face ? 'One face first' : reasons.includes('lighting') ? 'Adjust light' : 'Balanced', waiting);
  qualityCheck('detail', !!face && !reasons.includes('blur') && !reasons.includes('face_too_small') && !reasons.includes('face_clipped') && !reasons.includes('alignment_unreliable'),
    !face ? 'One face first' : reasons.includes('face_clipped') ? 'Adjust framing' : reasons.includes('alignment_unreliable') ? 'Turn toward camera' : reasons.includes('blur') ? 'Hold still' : reasons.includes('face_too_small') ? 'Move closer' : 'Usable', waiting);
  $('observation-count').textContent = `${samples} / ${needed}`;
  $('evidence-progress').max = needed; $('evidence-progress').value = samples;
  let title = state.mode === 'image' ? 'Choose a research image' : 'Start with a clear view';
  let description = state.mode === 'image' ? 'Select a consenting participant’s image. Image tests use one observation, separately from live tracking.'
    : 'Start your camera or choose a consenting participant’s image. We’ll help you capture usable evidence.';
  let step = 'STEP 01 / 03';
  if (faces.length > 1) {
    title = 'One participant at a time'; description = 'Multiple faces can be processed, but enrollment needs exactly one. Keep only the consenting participant in view.'; step = 'STEP 02 / 03';
  } else if (face && reasons.length) {
    title = reasons.includes('lighting') ? 'A little more balanced light' : reasons.includes('blur') ? 'Let’s sharpen the view' : 'Bring the face a little closer';
    description = reasons.includes('lighting') ? 'Use softer light from the front. Avoid a bright window behind the participant.' : reasons.includes('blur') ? 'Hold still or choose a sharper image. A clearer observation helps the recognition process.' : 'The face needs more visible detail. Move closer to the camera or choose a higher-detail image.';
    if (reasons.includes('face_clipped')) { title = 'Keep the whole face inside the frame'; description = 'Include the forehead and chin. Move back slightly or adjust the camera height before recognition.'; }
    if (reasons.includes('alignment_unreliable')) { title = 'A clearer view of the landmarks'; description = 'Turn slightly toward the camera so the eyes and nose can be aligned reliably.'; }
    step = 'STEP 02 / 03';
  } else if (readiness?.ready) {
    title = face?.status === 'candidate' ? 'A candidate is ready for review' : face?.status === 'unknown' ? 'No acceptable gallery match' : face?.status === 'ambiguous' ? 'The evidence is ambiguous' : 'Ready for your next step';
    description = face?.status === 'candidate' ? 'Compare the probe and enrollment reference below. You make the final demonstrative decision.' : face?.status === 'unknown' ? 'No enrolled identity met the current policy. You can enroll this consenting participant or test another observation.' : face?.status === 'ambiguous' ? 'Two identities are too close under the current margin. Gather a clearer observation; no candidate alert has been created.' : 'Your capture is usable. Enroll the consenting participant, or use another capture to test the gallery.';
    step = 'STEP 03 / 03';
  } else if (face) {
    title = 'Building a clearer picture'; description = `Keep the face steady while we collect ${needed} usable observations. Low-quality frames will be excluded.`; step = 'STEP 02 / 03';
  } else if (state.last && !faces.length) {
    title = 'No face detected yet'; description = state.mode === 'image' ? 'Try an image with a larger, unobstructed face and even lighting.' : 'Look toward the camera and move closer. Check that the face is visible and well lit.';
  }
  $('assistant-title').textContent = title; $('assistant-description').textContent = description; $('assistant-step').textContent = step;
  $('enrollment-hint').textContent = readiness?.ready ? 'A consent record is required before saving.' : 'Available when your capture is ready.';
  controls();
}
const statusLabels = { candidate: 'Candidate for review', unknown: 'No acceptable match', ambiguous: 'Ambiguous match',
  empty_gallery: 'Ready to enroll', insufficient_evidence: 'Insufficient evidence' };
function renderObservations() {
  const faces = state.last?.faces || [];
  $('observations-panel').hidden = !faces.length;
  $('observations').replaceChildren();
  for (const face of faces) {
    const card = el('article', undefined, 'observation');
    card.append(el('span', statusLabels[face.status] || face.status,
      `status-label${['ambiguous', 'insufficient_evidence'].includes(face.status) ? ' warning' : ''}`));
    card.append(el('h3', face.participant || `Temporary track ${face.track}`));
    const measured = face.score === null ? `${face.samples} usable observation${face.samples === 1 ? '' : 's'}`
      : `Cosine ${face.score.toFixed(3)} · ${face.samples} observation${face.samples === 1 ? '' : 's'}`;
    card.append(el('p', measured));
    const reasons = face.quality.reasons;
    if (reasons.length) card.append(el('p', reasons.map(reason => ({ blur: 'Image blur', lighting: 'Lighting', face_too_small: 'Small face', face_clipped: 'Face partly outside frame', alignment_unreliable: 'Unreliable landmarks' }[reason] || reason)).join(' · ')));
    $('observations').append(card);
  }
}
function paint(result) {
  state.last = result;
  const canvas = $('overlay'); canvas.width = result.width; canvas.height = result.height;
  canvas.hidden = false;
  const ctx = canvas.getContext('2d'); ctx.font = '500 12px Segoe UI, sans-serif'; ctx.lineWidth = 2;
  for (const face of result.faces) {
    let [x, y, width, height] = face.box;
    if (state.mirror && result.source === 'camera') x = result.width - x - width;
    ctx.strokeStyle = face.status === 'candidate' ? '#afe4b0' : '#eed8a6'; ctx.strokeRect(x, y, width, height);
    const label = face.participant || statusLabels[face.status] || face.status;
    const labelWidth = Math.min(ctx.measureText(label).width + 15, result.width - x);
    const labelY = Math.max(0, y - 25);
    ctx.fillStyle = '#172d25e8'; ctx.fillRect(x, labelY, labelWidth, 23);
    ctx.fillStyle = '#e4efe4'; ctx.fillText(label, x + 7, labelY + 16);
  }
  $('frame-dimensions').textContent = `${result.width} × ${result.height}`;
  if (state.status) {
    state.status.summary = result.summary; state.status.pending = result.pending; state.status.readiness = result.readiness;
  }
  renderMetrics(); renderAssistant(); renderObservations(); renderReviews();
}
function renderParticipants(force = false) {
  const records = state.status?.participant_details || [], search = $('participant-search').value.trim().toLowerCase();
  const signature = JSON.stringify(records) + search;
  $('gallery-total').textContent = records.length;
  if (!force && signature === participantSignature) return;
  participantSignature = signature;
  const container = $('participants-grid'); container.replaceChildren();
  const matching = records.filter(record => record.id.toLowerCase().includes(search));
  if (!matching.length) {
    const empty = el('div', undefined, 'empty-state');
    const mark = el('div', undefined, 'empty-icon'); mark.append(icon('users'));
    empty.append(mark, el('h3', search ? 'No matching research IDs.' : 'Your gallery starts with one participant.'),
      el('p', search ? 'Try a different ID or clear your search.' : 'Capture a consenting participant, then save their research ID.'));
    if (!search) { const add = button('Go to capture workspace', 'arrow'); add.onclick = () => view('workspace'); empty.append(add); }
    container.append(empty); return;
  }
  for (const record of matching) {
    const card = el('article', undefined, 'participant-card');
    if (record.reference) { const image = el('img'); image.src = `data:image/jpeg;base64,${record.reference}`; image.alt = `Encrypted enrollment reference for ${record.id}`; card.append(image); }
    else { const avatar = el('span', undefined, 'participant-avatar'); avatar.append(icon('users')); card.append(avatar); }
    const remove = button('', 'trash', 'icon-button'); remove.setAttribute('aria-label', `Delete ${record.id}`);
    remove.onclick = () => { state.deleteId = record.id; $('delete-heading').textContent = `Delete ${record.id}?`; modal('delete-dialog'); };
    const label = el('span', undefined, 'label'); label.append(icon('lock'), document.createTextNode('ENCRYPTED · CONSENT RECORDED'));
    card.append(remove, el('h3', record.id), el('p', `${date(record.enrolled_at)} · ${record.view_count || 1} view(s) · ${record.source === 'image' ? 'Image enrollment' : 'Camera enrollment'}`), label);
    container.append(card);
  }
}
function renderReviews(force = false) {
  const records = state.status?.pending || [], signature = records.map(record => record.id).join(',');
  if (!force && signature === reviewSignature) {
    for (const record of records) {
      for (const timer of document.querySelectorAll(`[data-review-expiry="${record.id}"]`)) timer.textContent = `Evidence expires in ${record.expires_in_seconds}s`;
    }
    return;
  }
  reviewSignature = signature;
  renderReviewCards($('reviews'), records);
  renderReviewCards($('reports-live-reviews'), records);
}
function renderReviewCards(container, records) {
  container.replaceChildren();
  if (!records.length) {
    const empty = el('div', undefined, 'empty-state small-empty'), mark = el('div', undefined, 'empty-icon');
    mark.append(icon('shield')); empty.append(mark, el('h3', 'You’re all caught up.'),
      el('p', 'Candidate matches will appear here, with evidence for you to compare.')); container.append(empty); return;
  }
  for (const record of records) {
    const card = el('article', undefined, 'review-card');
    const heading = el('div', undefined, 'review-card-top');
    heading.append(el('strong', record.participant));
    const expiry = el('small', `Evidence expires in ${record.expires_in_seconds}s`); expiry.dataset.reviewExpiry = record.id; heading.append(expiry);
    const evidence = el('div', undefined, 'review-evidence'), pair = el('div', undefined, 'evidence-pair');
    for (const [imageData, label] of [[record.evidence, 'Current observation'], [record.reference, 'Enrollment reference']]) {
      const figure = el('figure');
      if (imageData) { const image = el('img'); image.src = `data:image/jpeg;base64,${imageData}`; image.alt = `${label} for ${record.participant}`; figure.append(image); }
      else figure.append(el('div', 'No saved reference', 'no-reference'));
      figure.append(el('figcaption', label)); pair.append(figure);
    }
    const data = el('div', undefined, 'review-data');
    data.append(el('strong', record.score.toFixed(3)), el('p', 'Cosine similarity · not an identity probability'),
      el('small', `${record.source === 'image' ? 'Single-image test' : 'Camera track'} · ${record.samples} observation${record.samples === 1 ? '' : 's'} · ${date(record.captured_at, true)}`));
    data.append(el('p', record.gap === null ? 'Only one enrolled identity; ambiguity gap unavailable.' : `Distinct-identity gap ${record.gap.toFixed(3)}`));
    evidence.append(pair, data);
    const actions = el('div', undefined, 'review-actions');
    for (const [action, text, mark] of [['confirm', 'Confirm demo alert', 'check'], ['reject', 'Reject candidate', 'close'], ['uncertain', 'Mark uncertain', 'help']]) {
      const actionButton = button(text, mark, `button ${action === 'confirm' ? 'primary' : 'secondary'}${action === 'uncertain' ? ' review-uncertain' : ''}`);
      actionButton.onclick = async () => {
        actions.querySelectorAll('button').forEach(value => { value.disabled = true; });
        try {
          await api(`/api/review/${record.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }) });
          toast(action === 'confirm' ? 'Reviewer-confirmed demonstrative alert recorded.' : action === 'reject' ? 'Candidate rejected. No alert generated.' : 'Review marked uncertain. No alert generated.');
          await refresh();
        } catch (error) { toast(error.message, true); await refresh().catch(() => {}); }
      };
      actions.append(actionButton);
    }
    card.append(heading, evidence, actions); container.append(card);
  }
}
function renderActivity(force = false) {
  const records = state.status?.activity || [], signature = records.map(record => record.id).join(',');
  if (!force && activitySignature === signature) return;
  activitySignature = signature; const container = $('activity-list'); container.replaceChildren();
  if (!records.length) {
    const empty = el('div', undefined, 'empty-state'), mark = el('div', undefined, 'empty-icon'); mark.append(icon('activity'));
    empty.append(mark, el('h3', 'A fresh start.'), el('p', 'Enroll a participant or review a candidate to begin your session timeline.')); container.append(empty); return;
  }
  for (const record of records) {
    const row = el('article', undefined, 'activity-row'), symbol = el('span', undefined, 'activity-symbol');
    symbol.append(icon(({ enrollment: 'users', candidate: 'scan', confirm: 'check', reject: 'close', uncertain: 'help', deletion: 'trash', reset: 'activity' })[record.kind] || 'activity'));
    const text = el('div'); text.append(el('p', record.text), el('small', record.participant || 'Local research session'));
    const time = el('time', date(record.at, true)); time.dateTime = record.at;
    row.append(symbol, text, time); container.append(row);
  }
}
function renderSettings() {
  if (!state.status) return;
  const data = state.status;
  function cells(container, values) {
    $(container).replaceChildren();
    for (const [label, value] of values) { const cell = el('div', undefined, 'settings-cell'); cell.append(el('span', label), el('strong', value)); $(container).append(cell); }
  }
  cells('engine-details', [['Runtime', data.runtime], ['Application', `v${data.version}`], ['Python', data.system.python], ['OpenCV', data.system.opencv]]);
  cells('policy-details', [['Cosine threshold', String(data.policy.threshold)], ['Distinct-identity gap', String(data.policy.margin)], ['Camera observations', String(data.policy.min_samples)], ['Image observations', '1 · separate snapshot mode']]);
  $('model-details').textContent = `Model: ${data.model}. Policy: ${data.policy.version}.`;
}
async function refresh() {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const data = await api('/api/status'); state.status = data; setConnection(true);
    sessionStorage.setItem('faceid.session', state.token);
    renderMetrics(); renderAssistant(); renderParticipants(); renderReviews(); renderActivity(); renderSettings();
    renderTestStatus();
    if (state.view === 'diagnostics') loadDiagnostics().catch(error => toast(error.message,true));
    renderReportSettings();
    if (state.view === 'reports') loadReports().catch(error => toast(error.message, true));
    return data;
  })();
  try { return await refreshPromise; } finally { refreshPromise = null; }
}
function disposePreview() {
  if (state.imageURL) URL.revokeObjectURL(state.imageURL);
  state.imageURL = null; state.imageBlob = null; state.imageName = '';
  $('image-preview').removeAttribute('src'); $('image-preview').hidden = true;
}
function clearCanvas() {
  const canvas = $('overlay'); canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height); canvas.hidden = true;
  state.last = null; $('observations-panel').hidden = true; $('frame-dimensions').textContent = '—';
}
async function stopCapture({ clear = false, keepImage = false } = {}) {
  state.running = false; state.epoch += 1; clearTimeout(state.timer);
  if (state.stream) state.stream.getTracks().forEach(track => track.stop());
  state.stream = null; $('video').srcObject = null; $('video').hidden = true;
  const pending = state.framePromise;
  if (pending) { try { await pending; } catch {} }
  state.framePromise = null;
  if (!keepImage) { disposePreview(); clearCanvas(); $('stage-empty').hidden = false; }
  $('capture-badge').classList.remove('is-live'); $('capture-badge').replaceChildren(el('span', undefined, 'status-dot'), document.createTextNode('No camera active'));
  $('source-indicator').className = 'pill neutral'; $('source-indicator').replaceChildren(el('span', undefined, 'status-dot offline'), document.createTextNode('Standby'));
  $('stage-caption').textContent = 'Captured images are retained only when evidence recording is enabled.';
  if (state.connected) await api(clear ? '/api/reset' : '/api/capture/stop', { method: 'POST' });
  if (clear) $('reviews').replaceChildren();
  capture.width = capture.height = 0;
  controls();
}
async function mode(value) {
  if (state.busy || value === state.mode) return;
  await stopCapture(); state.mode = value;
  $('mode-camera').setAttribute('aria-selected', String(value === 'camera'));
  $('mode-image').setAttribute('aria-selected', String(value === 'image'));
  $('camera-select-wrap').hidden = value !== 'camera'; $('image-mode-label').hidden = value !== 'image';
  $('stage-start').hidden = value !== 'camera';
  $('capture-stage').classList.toggle('mirrored', state.mirror && value === 'camera');
  if (state.connected) await refresh();
  renderAssistant(); controls();
}
async function cameras() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  const selected = $('camera-select').value;
  const options = [new Option('Default camera', '')];
  const devices = await navigator.mediaDevices.enumerateDevices();
  for (const [index, device] of devices.filter(value => value.kind === 'videoinput').entries()) {
    options.push(new Option(device.label || `Camera ${index + 1}`, device.deviceId));
  }
  $('camera-select').replaceChildren(...options);
  if (options.some(option => option.value === selected)) $('camera-select').value = selected;
}
async function startCamera() {
  if (!state.connected) { modal('connect-dialog'); return; }
  if (state.running || state.busy) return;
  if (!navigator.mediaDevices?.getUserMedia) { banner('Camera access needs a supported browser at the private localhost URL. You can also use Test an image.'); return; }
  setBusy(true);
  try {
    if (state.mode !== 'camera') { setBusy(false); await mode('camera'); setBusy(true); }
    await stopCapture();
    const cameraId = $('camera-select').value;
    state.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: $('capture-resolution').value === '1280' ? 1280 : 640 }, height: { ideal: $('capture-resolution').value === '1280' ? 720 : 480 }, ...(cameraId ? { deviceId: { exact: cameraId } } : {}) }, audio: false });
    $('video').srcObject = state.stream; $('video').hidden = false; await $('video').play();
    state.running = true; state.epoch += 1;
    state.stream.getVideoTracks().forEach(track => track.addEventListener('ended', () => {
      if (state.running) stopCapture().then(() => refresh()).then(() => banner('Camera connection ended. Reconnect the camera or choose an image.')).catch(error => toast(error.message, true));
    }));
    $('stage-empty').hidden = true; $('banner').hidden = true;
    $('capture-badge').classList.add('is-live'); $('capture-badge').replaceChildren(el('span', undefined, 'status-dot'), document.createTextNode('Camera live'));
    $('source-indicator').className = 'pill live'; $('source-indicator').replaceChildren(el('span', undefined, 'status-dot'), document.createTextNode('Live camera'));
    $('stage-caption').textContent = 'Live capture · check the recording indicator above';
    await cameras(); setBusy(false); tick(state.epoch);
  } catch (error) {
    if (state.stream) state.stream.getTracks().forEach(track => track.stop());
    state.stream = null; $('video').hidden = true;
    const help = error.name === 'NotAllowedError' ? 'Camera permission was blocked. Allow camera access in your browser, or choose an image.' : error.name === 'NotFoundError' ? 'No camera was found. Connect one or choose Test an image.' : error.name === 'NotReadableError' ? 'The camera may be in use by another app. Close that app and try again.' : error.message;
    banner(help); toast('Camera could not start. Image testing is available.', true);
  } finally { setBusy(false); }
}
async function tick(epoch) {
  if (!state.running || epoch !== state.epoch) return;
  if (state.busy) { state.timer = setTimeout(() => tick(epoch), 150); return; }
  try {
    const video = $('video');
    if (video.readyState < 2) { state.timer = setTimeout(() => tick(epoch), 150); return; }
    const detailed = $('capture-resolution').value === '1280';
    const ratio = Math.min(1, (detailed ? 1280 : 640) / video.videoWidth, (detailed ? 720 : 480) / video.videoHeight);
    capture.width = Math.round(video.videoWidth * ratio); capture.height = Math.round(video.videoHeight * ratio);
    capture.getContext('2d').drawImage(video, 0, 0, capture.width, capture.height);
    const jpeg = await new Promise(resolve => capture.toBlob(resolve, 'image/jpeg', .88));
    if (!state.running || epoch !== state.epoch || !jpeg) return;
    state.framePromise = api('/api/frame', { method: 'POST', headers: { 'Content-Type': 'image/jpeg', 'X-Capture-UTC': new Date().toISOString() }, body: jpeg });
    const result = await state.framePromise; state.framePromise = null;
    if (state.running && epoch === state.epoch) paint(result);
  } catch (error) {
    state.framePromise = null;
    await stopCapture().catch(() => {}); banner(error.message); toast('Capture paused. Check the engine connection and retry.', true); return;
  }
  if (state.running && epoch === state.epoch) state.timer = setTimeout(() => tick(epoch), 250);
}
function chooseImage() { if (!state.connected) modal('connect-dialog'); else if (!state.busy) $('image-input').click(); }
async function loadImage(file) {
  if (!file || state.busy) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { toast('Choose a JPEG, PNG or WebP image.', true); return; }
  if (file.size > 12 * 1024 * 1024) { toast('Choose an image smaller than 12 MB.', true); return; }
  let bitmap;
  try {
    if (state.mode !== 'image') await mode('image'); else await stopCapture();
    setBusy(true);
    bitmap = await createImageBitmap(file);
    const ratio = Math.min(1, 1280 / bitmap.width, 720 / bitmap.height);
    const canvas = document.createElement('canvas'); canvas.width = Math.round(bitmap.width * ratio); canvas.height = Math.round(bitmap.height * ratio);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', .9));
    if (!blob) throw new Error('This image could not be converted. Try another file.');
    state.imageBlob = blob; state.imageName = file.name; state.imageURL = URL.createObjectURL(blob);
    $('image-preview').src = state.imageURL; $('image-preview').hidden = false; $('stage-empty').hidden = true;
    $('source-indicator').className = 'pill live'; $('source-indicator').replaceChildren(icon('image'), document.createTextNode('Image test'));
    $('capture-badge').replaceChildren(icon('image'), document.createTextNode('Single observation'));
    $('stage-caption').textContent = `${file.name} · single-image engineering test`;
    await analyzeImage();
  } catch (error) { toast(error.message || 'This image could not be opened.', true); banner('Choose another image with a visible face.'); }
  finally { if (bitmap) bitmap.close(); setBusy(false); }
}
async function analyzeImage() {
  if (!state.imageBlob) return;
  const result = await api('/api/image', { method: 'POST', headers: { 'Content-Type': 'image/jpeg', 'X-Capture-UTC': new Date().toISOString() }, body: state.imageBlob });
  paint(result); await refresh();
}
function nextId() {
  const ids = new Set(state.status?.participants || []);
  for (let index = 1; index < 10000000; index++) { const candidate = `P${String(index).padStart(3, '0')}`; if (!ids.has(candidate)) return candidate; }
  return '';
}
function validateEnrollment() {
  const id = $('participant-id').value.trim(), valid = /^P[0-9]{3,8}$/.test(id), exists = state.status?.participants.includes(id);
  const adding = $('enroll-mode').value === 'add_view';
  $('enroll-submit').disabled = !valid || (adding ? !exists : exists) || !$('consent').checked || state.busy || !!state.status?.experiment?.active;
  $('participant-validation').textContent = adding ? 'Use an existing ID and a separate capture of the same person. Up to five views.' : exists ? 'This ID is already enrolled. Choose another ID.' : 'P followed by 3–8 digits, for example P001.';
}
function openEnrollment(action = 'new') {
  if (!state.status?.readiness.ready) { toast('Capture one usable face before enrolling.', true); return; }
  const adding = action === 'add_view'; $('enroll-mode').value = adding ? 'add_view' : 'new';
  $('participant-id').value = adding ? state.status.participants[0] || '' : nextId(); $('consent').checked = false; $('enroll-error').hidden = true;
  validateEnrollment(); modal('enroll-dialog');
}
async function enroll() {
  validateEnrollment(); if ($('enroll-submit').disabled) return;
  const participant = $('participant-id').value.trim(); setBusy(true); validateEnrollment();
  try {
    if (state.framePromise) await state.framePromise;
    await api('/api/enroll', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ participant, consent: $('consent').checked, mode: $('enroll-mode').value, view_label: $('enroll-view-label').value }) });
    closeModal('enroll-dialog'); await stopCapture(); await refresh();
    toast(`${participant} saved. Use a separate capture to test recognition.`);
  } catch (error) { $('enroll-error').textContent = error.message; $('enroll-error').hidden = false; }
  finally { setBusy(false); validateEnrollment(); }
}
async function connect() {
  $('connect-submit').disabled = true; $('connect-error').hidden = true;
  let value = $('access-key').value.trim();
  if (value.includes('#token=')) value = new URLSearchParams(value.split('#')[1]).get('token') || '';
  if (value) state.token = value;
  try { await refresh(); closeModal('connect-dialog'); $('access-key').value = ''; $('banner').hidden = true; toast('Your local workspace is connected.'); }
  catch (error) { $('connect-error').textContent = error.message; $('connect-error').hidden = false; }
  finally { $('connect-submit').disabled = false; }
}
function reviewQueue() { view('workspace'); $('review-section').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' }); }
function commands() {
  return [
    { text: 'Start live camera', icon: 'camera', hint: 'Capture', run: startCamera, disabled: state.running || state.busy },
    { text: 'Choose a research image', icon: 'image', hint: 'Test', run: chooseImage, disabled: state.busy },
    { text: 'Enroll current participant', icon: 'users', hint: 'Gallery', run: openEnrollment, disabled: !state.status?.readiness.ready },
    { text: 'Open participant gallery', icon: 'users', hint: 'Navigate', run: () => view('participants') },
    { text: 'Review candidate matches', icon: 'shield', hint: 'Review', run: reviewQueue },
    { text: 'Reviews, evidence and Excel reports', icon: 'shield', hint: 'Report', run: () => view('reports') },
    { text: 'Diagnostics and recorded tests', icon: 'terminal', hint: 'Evidence', run: () => view('diagnostics') },
    { text: 'Show session activity', icon: 'activity', hint: 'Navigate', run: () => view('activity') },
    { text: 'Engine and policy settings', icon: 'settings', hint: 'Details', run: () => modal('settings-dialog') },
    { text: 'Getting started', icon: 'help', hint: 'Guide', run: () => modal('help-dialog') },
  ];
}
function renderCommands() {
  const query = $('command-search').value.toLowerCase(), container = $('command-results'); container.replaceChildren();
  for (const command of commands().filter(value => value.text.toLowerCase().includes(query))) {
    const value = button(command.text, command.icon, 'command-item'); value.append(el('span', command.hint)); value.disabled = !!command.disabled;
    value.onclick = () => { closeModal('command-dialog'); Promise.resolve(command.run()).catch(error => toast(error.message, true)); };
    container.append(value);
  }
  if (!container.children.length) container.append(el('p', 'No actions match. Try camera, gallery or review.', 'footnote'));
}
function openCommands() {
  if (document.querySelector('dialog[open]')) return;
  $('command-search').value = ''; renderCommands(); modal('command-dialog');
}

for (const value of document.querySelectorAll('[data-view]')) value.onclick = () => view(value.dataset.view);
for (const value of document.querySelectorAll('[data-close]')) value.onclick = () => value.closest('dialog').close();
for (const dialog of document.querySelectorAll('dialog')) dialog.addEventListener('click', event => {
  if (event.target !== dialog) return;
  const rect = dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
});
document.querySelector('.brand').onclick = event => { event.preventDefault(); view('workspace'); };
$('mode-camera').onclick = () => mode('camera').catch(error => toast(error.message, true));
$('mode-image').onclick = () => mode('image').catch(error => toast(error.message, true));
$('stage-start').onclick = startCamera; $('stage-upload').onclick = chooseImage;
$('capture-primary').onclick = () => state.mode === 'camera' ? startCamera() : chooseImage();
$('capture-stop').onclick = async () => { try { await stopCapture(); await refresh(); toast('Camera stopped. Pending review evidence remains available briefly.'); } catch (error) { toast(error.message, true); } };
$('clear-capture').onclick = async () => { try { await stopCapture({ clear: true }); reviewSignature = '!'; await refresh(); toast('Capture and pending evidence cleared. Your gallery is unchanged.'); } catch (error) { toast(error.message, true); } };
$('mirror-toggle').onclick = () => { state.mirror = !state.mirror; $('mirror-toggle').setAttribute('aria-pressed', String(state.mirror)); $('capture-stage').classList.toggle('mirrored', state.mirror && state.mode === 'camera'); if (state.last) paint(state.last); };
$('camera-select').onchange = async () => { if (state.running) { try { await stopCapture(); await startCamera(); } catch (error) { toast(error.message, true); } } };
$('image-input').onchange = event => { const file = event.target.files[0]; event.target.value = ''; loadImage(file); };
$('analyze-again').onclick = async () => { setBusy(true); try { await analyzeImage(); } catch (error) { toast(error.message, true); } finally { setBusy(false); } };
$('enroll-open').onclick = openEnrollment; $('enroll-submit').onclick = enroll;
$('participant-id').oninput = validateEnrollment; $('consent').onchange = validateEnrollment;
$('participant-search').oninput = () => renderParticipants();
$('participant-add').onclick = () => { view('workspace'); if (state.status?.readiness.ready) openEnrollment(); else toast('Capture one consenting participant to begin enrollment.'); };
$('delete-confirm').onclick = async () => {
  const id = state.deleteId; if (!id) return;
  $('delete-confirm').disabled = true;
  try { await api(`/api/participants/${encodeURIComponent(id)}`, { method: 'DELETE' }); closeModal('delete-dialog'); clearCanvas(); await refresh(); toast(`${id} deleted. Active evidence cleared.`); }
  catch (error) { toast(error.message, true); } finally { $('delete-confirm').disabled = false; }
};
for (const id of ['help-open', 'guide-button']) $(id).onclick = () => modal('help-dialog');
for (const id of ['settings-open', 'policy-info']) $(id).onclick = () => modal('settings-dialog');
$('next-action').onclick = () => state.status?.participants.length ? view('participants') : modal('help-dialog');
$('review-shortcut').onclick = reviewQueue;
$('connection-button').onclick = () => state.connected ? modal('settings-dialog') : modal('connect-dialog');
$('connect-submit').onclick = connect;
$('access-key').onkeydown = event => { if (event.key === 'Enter') connect(); };
$('banner-close').onclick = () => { $('banner').hidden = true; };
$('export-button').onclick = async () => {
  $('export-button').disabled = true;
  try {
    const data = await api('/api/export'), blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }), url = URL.createObjectURL(blob);
    const link = el('a'); link.href = url; link.download = `faceid-session-${new Date().toISOString().slice(0, 10)}.json`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('Session exported without images or embeddings.');
  } catch (error) { toast(error.message, true); } finally { controls(); }
};
$('command-open').onclick = openCommands; $('command-search').oninput = renderCommands;
$('command-dialog').onkeydown = event => {
  const buttons = Array.from($('command-results').querySelectorAll('button:not(:disabled)'));
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault(); const index = buttons.indexOf(document.activeElement), direction = event.key === 'ArrowDown' ? 1 : -1;
    buttons[(index + direction + buttons.length) % buttons.length]?.focus();
  } else if (event.key === 'Enter' && document.activeElement === $('command-search')) { event.preventDefault(); buttons[0]?.click(); }
};
document.addEventListener('keydown', event => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); openCommands(); } });
for (const eventName of ['dragenter', 'dragover']) $('capture-stage').addEventListener(eventName, event => { event.preventDefault(); if (state.connected) $('capture-stage').classList.add('drag-over'); });
$('capture-stage').addEventListener('dragleave', () => $('capture-stage').classList.remove('drag-over'));
$('capture-stage').addEventListener('drop', event => { event.preventDefault(); $('capture-stage').classList.remove('drag-over'); if (state.connected) loadImage(event.dataTransfer.files[0]); else modal('connect-dialog'); });
window.addEventListener('pagehide', () => {
  state.running = false; clearTimeout(state.timer);
  if (state.stream) state.stream.getTracks().forEach(track => track.stop());
  if (state.imageURL) URL.revokeObjectURL(state.imageURL);
  // Closing a browser page releases the camera; it must not erase durable experiment evidence.
});
setInterval(() => { if (state.connected && !state.busy && !document.hidden) refresh().catch(error => { banner(error.message); }); }, 2000);
renderMetrics(); renderAssistant(); renderParticipants(true); renderReviews(true); renderActivity(true); controls();
if (state.token) refresh().then(() => cameras()).catch(error => { setConnection(false); $('connect-error').textContent = error.message; $('connect-error').hidden = false; modal('connect-dialog'); });
else { setConnection(false); modal('connect-dialog'); }

// Durable report evidence is opt-in; the live queue continues to use its original view.
const reportState = { mode: 'pending', page: 1, total: 0, rows: [], selected: new Set(),
  signature: '', request: 0, detailId: null, deleteId: null };
const reportOutcomeLabels = { pending: 'Pending review', confirmed: 'Confirmed', rejected: 'Rejected',
  uncertain: 'Uncertain', expired: 'Expired', cleared: 'Cleared' };
let reportSearchTimer;
function reportFilters() {
  return reportState.mode === 'pending' ? { status: 'pending' } : {
    search: $('report-search').value.trim(), status: $('report-status').value,
    source: $('report-source').value, date_from: $('report-date-from').value, date_to: $('report-date-to').value,
  };
}
function renderReportSettings() {
  const settings = state.status?.reports;
  if (!settings) return;
  if (!$('report-capture').disabled) $('report-capture').checked = settings.capture_enabled;
  $('report-capacity').textContent = `${settings.saved_count} / ${settings.capacity} records saved · ${settings.capture_enabled ? 'Capture on' : 'Capture off'}`;
  $('report-save-pending').disabled = !state.connected || !state.status.pending.length;
  const warning = settings.warning || (settings.at_capacity ? 'Evidence storage is full. Delete saved records before saving more.' : '');
  $('report-warning').hidden = !warning; $('report-warning').textContent = warning;
  reportSelectionLabel();
}
function reportSelectionLabel() {
  $('report-selected-count').textContent = `${reportState.selected.size} selected`;
  const currentCount = reportState.mode === 'pending' ? state.status?.pending.length || 0 : reportState.total;
  $('report-export-open').disabled = !state.connected || (!currentCount && !reportState.selected.size);
  $('report-export-open').querySelector('span').textContent = reportState.selected.size ? `Export selected (${reportState.selected.size})` : 'Export Excel';
  const checks = reportState.rows.map(record => reportState.selected.has(record.id));
  $('report-select-page').checked = checks.length > 0 && checks.every(Boolean);
  $('report-select-page').indeterminate = checks.some(Boolean) && !checks.every(Boolean);
}
async function loadReports(force = false) {
  if (!state.connected) return;
  const request = ++reportState.request;
  const query = new URLSearchParams({ ...reportFilters(), page: String(reportState.page) });
  const data = await api(`/api/reports?${query}`);
  if (request !== reportState.request) return;
  reportState.total = data.total;
  if (reportState.page > 1 && (reportState.page - 1) * data.page_size >= data.total) {
    reportState.page = Math.max(1, Math.ceil(data.total / data.page_size)); return loadReports(true);
  }
  reportState.rows = data.records;
  state.status.reports = data.settings;
  renderReportSettings();
  $('report-result-count').textContent = `${data.total} matching record${data.total === 1 ? '' : 's'} · UTC date filters`;
  $('report-page-label').textContent = `Page ${reportState.page} of ${Math.max(1, Math.ceil(data.total / data.page_size))}`;
  $('report-page-prev').disabled = reportState.page === 1;
  $('report-page-next').disabled = reportState.page * data.page_size >= data.total;
  const signature = JSON.stringify(data.records);
  if (!force && signature === reportState.signature) return;
  reportState.signature = signature;
  const container = $('report-rows'); container.replaceChildren();
  if (!data.records.length) {
    const row = el('tr'), cell = el('td', 'No matching evidence. Capture a candidate, or reset your filters.', 'report-empty-row');
    cell.colSpan = 7; row.append(cell); container.append(row); reportSelectionLabel(); return;
  }
  for (const record of data.records) {
    const row = el('tr'), selection = el('td'), checkbox = el('input'); checkbox.type = 'checkbox';
    checkbox.setAttribute('aria-label', `Select evidence ${record.id}`); checkbox.checked = reportState.selected.has(record.id);
    checkbox.onchange = () => {
      if (checkbox.checked && reportState.selected.size >= 100) { checkbox.checked = false; toast('Select up to 100 records per export.', true); return; }
      if (checkbox.checked) reportState.selected.add(record.id); else reportState.selected.delete(record.id);
      reportSelectionLabel();
    };
    selection.append(checkbox); row.append(selection);
    const identity = el('td'); identity.append(el('strong', record.participant), el('small', new Date(record.captured_at).toLocaleString()),
      el('small', record.saved ? 'Encrypted saved evidence' : 'Unsaved · expires with live queue')); row.append(identity);
    const status = el('td'); status.append(el('span', reportOutcomeLabels[record.status], `outcome-badge ${record.status}`));
    if (record.reviewer) status.append(el('small', record.reviewer)); row.append(status);
    const score = el('td'); score.append(el('strong', record.score.toFixed(3)), el('small', `${record.source === 'image' ? 'Single image' : 'Camera track'} · ${record.samples} obs.`)); row.append(score);
    for (const [dataUrl, label] of [[record.evidence, 'Probe'], [record.reference, 'Enrollment reference']]) {
      const cell = el('td');
      if (dataUrl) { const image = el('img'); image.src = `data:image/jpeg;base64,${dataUrl}`; image.alt = `${label} for ${record.participant}`; image.loading = 'lazy'; cell.append(image); }
      else cell.append(el('small', 'Not retained'));
      row.append(cell);
    }
    const actions = el('td'), wrapper = el('div', undefined, 'report-row-actions');
    const details = button('Details & notes', 'image'); details.onclick = () => openReportDetail(record.id);
    const remove = button('', 'trash', 'icon-button'); remove.setAttribute('aria-label', `Delete evidence ${record.id}`);
    remove.onclick = () => { reportState.deleteId = record.id; modal('report-delete-dialog'); };
    wrapper.append(details, remove); actions.append(wrapper); row.append(actions); container.append(row);
  }
  reportSelectionLabel();
}
async function reportTab(value) {
  reportState.mode = value; reportState.page = 1; reportState.selected.clear(); reportState.signature = '';
  $('report-tab-pending').setAttribute('aria-selected', String(value === 'pending'));
  $('report-tab-history').setAttribute('aria-selected', String(value === 'history'));
  $('reports-pending-panel').hidden = value !== 'pending'; $('reports-history-panel').hidden = value !== 'history';
  await loadReports(true);
}
async function openReportDetail(id) {
  try {
    const record = await api(`/api/reports/${id}`); reportState.detailId = id;
    $('report-detail-title').textContent = `${record.participant} · ${reportOutcomeLabels[record.status]}`;
    const container = $('report-detail-images'); container.replaceChildren();
    for (const [encoded, label] of [[record.evidence, 'Probe observation'], [record.reference, 'Enrollment reference']]) {
      const figure = el('figure');
      if (encoded) { const image = el('img'); image.src = `data:image/jpeg;base64,${encoded}`; image.alt = label; figure.append(image); }
      else figure.append(el('div', 'No retained image', 'no-reference'));
      figure.append(el('figcaption', label)); container.append(figure);
    }
    $('report-detail-metadata').replaceChildren();
    for (const [label, value] of [['Captured (UTC)', record.captured_at], ['Cosine similarity', record.score.toFixed(3)],
      ['Source / observations', `${record.source} / ${record.samples}`], ['Identity gap', record.gap === null ? 'N/A · one gallery identity' : record.gap.toFixed(3)]]) {
      const cell = el('div', undefined, 'settings-cell'); cell.append(el('span', label), el('strong', value)); $('report-detail-metadata').append(cell);
    }
    $('report-reviewer').value = record.reviewer || ''; $('report-notes').value = record.notes || '';
    $('report-detail-error').hidden = true; modal('report-detail-dialog');
  } catch (error) { toast(error.message, true); loadReports().catch(() => {}); }
}
function openReportExport() {
  const selected = reportState.selected.size;
  $('report-export-scope').textContent = selected ? `Export ${selected} selected evidence record${selected === 1 ? '' : 's'}.` :
    reportState.mode === 'pending' ? 'Export the current pending review queue.' : `Export all ${reportState.total} records matching the current filters.`;
  $('report-export-error').hidden = true; modal('report-export-dialog');
}
$('report-export-open').onclick = openReportExport;
$('report-tab-pending').onclick = () => reportTab('pending').catch(error => toast(error.message, true));
$('report-tab-history').onclick = () => reportTab('history').catch(error => toast(error.message, true));
$('report-capture').onchange = async () => {
  const enabled = $('report-capture').checked; $('report-capture').disabled = true;
  try {
    await api('/api/reports/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ capture_enabled: enabled }) });
    await refresh(); await loadReports(true);
    toast(enabled ? 'New candidate images will be saved encrypted for reporting.' : 'Automatic evidence capture is off. Existing saved records remain until deleted.');
  } catch (error) { $('report-capture').checked = !enabled; toast(error.message, true); }
  finally { $('report-capture').disabled = false; renderReportSettings(); }
};
$('report-save-pending').onclick = async () => {
  $('report-save-pending').disabled = true;
  try { const result = await api('/api/reports/save-pending', { method: 'POST' }); await refresh(); await loadReports(true); toast(`${result.saved} new evidence record(s) saved encrypted.`); }
  catch (error) { toast(error.message, true); } finally { renderReportSettings(); }
};
function filterReports() { reportState.page = 1; reportState.selected.clear(); loadReports(true).catch(error => toast(error.message, true)); }
$('report-search').oninput = () => { clearTimeout(reportSearchTimer); reportSearchTimer = setTimeout(filterReports, 300); };
for (const id of ['report-status', 'report-source', 'report-date-from', 'report-date-to']) $(id).onchange = filterReports;
$('report-filters-clear').onclick = () => { for (const id of ['report-search', 'report-status', 'report-source', 'report-date-from', 'report-date-to']) $(id).value = ''; filterReports(); };
$('report-page-prev').onclick = () => { reportState.page = Math.max(1, reportState.page - 1); loadReports(true).catch(error => toast(error.message, true)); };
$('report-page-next').onclick = () => { reportState.page += 1; loadReports(true).catch(error => toast(error.message, true)); };
$('report-select-page').onchange = () => {
  const selected = $('report-select-page').checked;
  for (const record of reportState.rows) {
    if (selected && reportState.selected.size < 100) reportState.selected.add(record.id);
    else if (!selected) reportState.selected.delete(record.id);
  }
  reportState.signature = ''; loadReports(true).catch(error => toast(error.message, true));
};
$('report-notes-save').onclick = async () => {
  $('report-notes-save').disabled = true; $('report-detail-error').hidden = true;
  try {
    await api(`/api/reports/${reportState.detailId}/notes`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reviewer: $('report-reviewer').value, notes: $('report-notes').value }) });
    closeModal('report-detail-dialog'); await refresh(); await loadReports(true); toast('Evidence and report notes saved encrypted.');
  } catch (error) { $('report-detail-error').textContent = error.message; $('report-detail-error').hidden = false; }
  finally { $('report-notes-save').disabled = false; }
};
$('report-delete-confirm').onclick = async () => {
  $('report-delete-confirm').disabled = true;
  try {
    await api(`/api/reports/${reportState.deleteId}`, { method: 'DELETE' });
    reportState.selected.delete(reportState.deleteId); closeModal('report-delete-dialog'); await refresh(); await loadReports(true); toast('Evidence deleted from report storage and the live queue.');
  } catch (error) { toast(error.message, true); } finally { $('report-delete-confirm').disabled = false; }
};
$('report-export-confirm').onclick = async () => {
  $('report-export-confirm').disabled = true; $('report-export-error').hidden = true;
  const selected = Array.from(reportState.selected);
  const body = { ...(selected.length ? { ids: selected } : reportFilters()), title: $('report-title').value.trim(), prepared_by: $('report-prepared-by').value.trim() };
  try {
    const blob = await api('/api/reports/export', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }, true);
    const url = URL.createObjectURL(blob), link = el('a'); link.href = url; link.download = `faceid-review-evidence-${new Date().toISOString().slice(0, 10)}.xlsx`;
    document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    closeModal('report-export-dialog'); toast('Excel exported with embedded probe and enrollment images.');
  } catch (error) { $('report-export-error').textContent = error.message; $('report-export-error').hidden = false; }
  finally { $('report-export-confirm').disabled = false; }
};


$('enroll-add-view').onclick = () => openEnrollment('add_view');
$('enroll-mode').onchange = () => { $('participant-id').value = $('enroll-mode').value === 'add_view' ? state.status.participants[0] || '' : nextId(); validateEnrollment(); };

const testState = { id: null, page: 1, sessions: [], signature: '', urls: [] };
function renderTestStatus() {
  const active = state.status?.experiment?.active;
  const warning = state.status?.experiment?.warning;
  const logFailure = state.status?.diagnostics?.healthy === false;
  $('test-status').textContent = warning || (logFailure ? 'Application logging failed. Check Diagnostics and disk space.' : active ?
    `Recording · ${active.label} · ${active.frames} observations · ${active.snapshots} capture pairs` :
    'Application logs are automatic. Captured test evidence is not recording.');
  $('test-dot').classList.toggle('offline', !active);
  document.querySelector('.test-recording-bar').classList.toggle('is-recording', !!active);
  $('nav-recording').hidden = !active && !warning && !logFailure;
  $('nav-recording').textContent = warning || logFailure ? '!' : 'REC';
  $('test-start-open').hidden = !!active;
  $('test-start-open').disabled = !state.connected;
  $('test-stop').hidden = !active;
  $('diagnostics-start').disabled = !!active || !state.connected;
  $('diagnostics-stop').hidden = !active;
  controls();
}
function openTestSetup() {
  $('test-start-error').hidden = true;
  $('test-consent').checked = false;
  validateTestSetup(); modal('test-start-dialog');
}
function validateTestSetup() {
  $('test-start-confirm').disabled = !$('test-label').value.trim() || !$('test-consent').checked;
}
async function downloadBinary(path, name) {
  const blob = await api(path, {}, true), url = URL.createObjectURL(blob), link = el('a');
  link.href = url; link.download = name; document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function loadDiagnostics() {
  const data = await api('/api/diagnostics');
  testState.sessions = data.sessions;
  if (testState.id && !data.sessions.some(item => item.id === testState.id)) {
    testState.id = null; $('test-evidence-panel').hidden = true;
  }
  $('logs-health').textContent = data.logging.healthy ? 'Application logging is healthy' : 'Application logging failed — check disk space and permissions';
  $('operations-log').textContent = data.recent_logs.map(value => JSON.stringify(value)).join('\n');
  const signature = JSON.stringify(data.sessions);
  if (signature !== testState.signature) {
    testState.signature = signature;
    const container = $('test-sessions'); container.replaceChildren();
    if (!data.sessions.length) container.append(el('p', 'No recorded tests yet. Start a test before reproducing a difficult capture.', 'footnote'));
    for (const item of data.sessions) {
      const row = el('div', undefined, 'test-session-row');
      const info = el('div'); info.append(el('strong', item.label), el('p', `${item.status} · ${item.frames} observations · ${item.snapshots} capture pairs · ${item.started_at}`, 'footnote'));
      const open = button('View captures', 'image');
      open.onclick = () => { testState.id = item.id; testState.page = 1; $('test-verification').textContent = ''; loadTestFrames().catch(error => toast(error.message,true)); };
      row.append(info, open); container.append(row);
    }
    if (testState.id) await loadTestFrames();
  }
}
async function loadTestFrames() {
  const id = testState.id;
  if (!id) return;
  const data = await api(`/api/experiments/${id}/frames?page=${testState.page}`);
  if (testState.id !== id) return;
  $('test-evidence-panel').hidden = false;
  $('test-evidence-title').textContent = data.session.label;
  const context = data.session.context;
  $('test-evidence-context').textContent = `${data.session.status} · ${context.pose} / ${context.lighting} / ${context.occlusion} · ${context.distance_m ?? 'unspecified'} metres · ${data.session.frames} observations`;
  $('test-download').disabled = data.session.status === 'recording';
  const container = $('test-frames'); container.replaceChildren();
  if (!data.frames.length) container.append(el('p', 'No captured images on this page. Return to Workspace and process a camera frame or image while recording.', 'footnote'));
  for (const frame of data.frames) {
    const card = el('article', undefined, 'test-frame-card');
    const outcome = frame.error_type || (frame.faces.length ? frame.faces.map(face => face.status).join(', ') : 'no_face');
    card.append(el('strong', outcome), el('p', frame.recorded_at, 'footnote'), el('code', frame.frame_id.slice(0,12)));
    const open = button('View original & annotated', 'image');
    open.onclick = () => openTestFrame(id, frame).catch(error => toast(error.message, true));
    card.append(open); container.append(card);
  }
  $('test-frames-page').textContent = `Page ${testState.page} · ${data.total_snapshots} captured pairs`;
  $('test-frames-prev').disabled = testState.page <= 1;
  $('test-frames-next').disabled = testState.page * data.page_size >= data.total_snapshots;
}
async function openTestFrame(id, frame) {
  clearTestImages();
  const container = $('test-frame-images'); container.replaceChildren();
  for (const [kind, caption] of [['original','Original captured JPEG'], ['annotated','Pipeline annotation']]) {
    const blob = await api(`/api/experiments/${id}/frames/${frame.frame_id}/${kind}`, {}, true);
    const url = URL.createObjectURL(blob); testState.urls.push(url);
    const figure = el('figure'), image = el('img'); image.src = url; image.alt = caption;
    figure.append(image, el('figcaption', caption)); container.append(figure);
  }
  $('test-frame-metadata').textContent = JSON.stringify(frame, null, 2); modal('test-frame-dialog');
}
function clearTestImages() { for (const url of testState.urls) URL.revokeObjectURL(url); testState.urls = []; }
$('test-frame-dialog').addEventListener('close', clearTestImages);
$('test-start-open').onclick = openTestSetup;
$('diagnostics-start').onclick = openTestSetup;
$('test-label').oninput = validateTestSetup;
$('test-consent').onchange = validateTestSetup;
$('test-start-confirm').onclick = async () => {
  $('test-start-confirm').disabled = true; $('test-start-error').hidden = true;
  const body = { label: $('test-label').value.trim(), consent: $('test-consent').checked,
    participants: $('test-participants').value.split(/[\s,]+/).filter(Boolean), pose: $('test-pose').value,
    lighting: $('test-lighting').value, occlusion: $('test-occlusion').value,
    distance_m: $('test-distance').value ? Number($('test-distance').value) : null, camera_label: $('test-camera-label').value.trim() };
  try {
    const item = await api('/api/experiments/start', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    testState.id = item.id; testState.page = 1;
    closeModal('test-start-dialog'); await refresh(); toast('Encrypted test recording started. Reproduce both successful and difficult captures.');
  } catch (error) { $('test-start-error').textContent = error.message; $('test-start-error').hidden = false; }
  finally { validateTestSetup(); }
};
$('test-stop').onclick = async () => {
  $('test-stop').disabled = true;
  try { await api('/api/experiments/stop',{method:'POST'}); await refresh(); toast('Recorded test stopped and retained. View it in Diagnostics & tests.'); }
  catch (error) { toast(error.message,true); }
  finally { $('test-stop').disabled = false; }
};
$('logs-download').onclick = () => downloadBinary('/api/diagnostics/logs','faceid-application-logs.zip').catch(error => toast(error.message,true));
$('test-verify').onclick = async () => {
  $('test-verify').disabled = true;
  try { const result = await api(`/api/experiments/${testState.id}/verify`,{method:'POST'}); $('test-verification').textContent = `Verified ${result.frames} observations and ${result.snapshots} captured pairs. ${result.scope}`; }
  catch (error) { $('test-verification').textContent = error.message; toast(error.message,true); }
  finally { $('test-verify').disabled = false; }
};
$('test-download').onclick = async () => {
  $('test-download').disabled = true;
  try { await downloadBinary(`/api/experiments/${testState.id}/export`,`faceid-test-${testState.id}.zip`); toast('Evidence exported decrypted. Protect the ZIP under your study consent.'); }
  catch (error) { toast(error.message,true); }
  finally { $('test-download').disabled = false; }
};
$('test-delete-open').onclick = () => modal('test-delete-dialog');
$('test-delete-confirm').onclick = async () => {
  $('test-delete-confirm').disabled = true;
  try { await api(`/api/experiments/${testState.id}`,{method:'DELETE'}); testState.id = null; $('test-evidence-panel').hidden = true; closeModal('test-delete-dialog'); await refresh(); await loadDiagnostics(); toast('Recorded test deleted from local storage.'); }
  catch (error) { toast(error.message,true); }
  finally { $('test-delete-confirm').disabled = false; }
};
$('test-frames-prev').onclick = () => { testState.page = Math.max(1,testState.page-1); loadTestFrames().catch(error => toast(error.message,true)); };
$('test-frames-next').onclick = () => { testState.page += 1; loadTestFrames().catch(error => toast(error.message,true)); };

$('diagnostics-stop').onclick = () => $('test-stop').click();
