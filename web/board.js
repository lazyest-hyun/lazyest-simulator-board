'use strict';
const $ = selector => document.querySelector(selector);
const button = (label, handler, title = label) => {
  const node = document.createElement('button');
  node.textContent = label; node.title = title;
  node.setAttribute('aria-label', title); node.addEventListener('click', handler);
  return node;
};
const status = message => { $('#status').textContent = message; };
let devices = [], ordered = [], lastNotices = [], refreshing = false, actionBusy = false;
const MAX_RESIDENT_FRAMES = 8;
const AUTO_INTERVAL = 3000;
const tiles = new Map(), previewing = new Set(), snapshots = new Map(), revisions = new Map();
const observed = new Map(), visible = new Set(), pending = new Map();
let active = null, queueTimer = null, liveCursor = 0, dismissed = false;
const observer = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(entries => {
  for (const entry of entries) {
    const id = observed.get(entry.target);
    if (!id) continue;
    if (entry.isIntersecting && entry.intersectionRatio >= .12) visible.add(id);
    else {
      visible.delete(id);
      if (pending.get(id)?.automatic) pending.delete(id);
      if (active?.id === id && active.automatic) active.controller.abort();
    }
  }
}, {threshold: [.12]});
const storage = {
  get(name, fallback) { try { return JSON.parse(localStorage.getItem('sim-board:' + name)) ?? fallback; } catch { return fallback; } },
  set(name, value) { try { localStorage.setItem('sim-board:' + name, JSON.stringify(value)); } catch {} }
};
const initial = storage.get('order', []);
ordered = Array.isArray(initial) ? initial.filter(id => typeof id === 'string') : [];
const preferred = String(storage.get('columns', 2));
$('#columns').value = ['1', '2', '3', '4'].includes(preferred) ? preferred : '2';
function columns() {
  $('#devices').className = 'grid columns-' + $('#columns').value;
  storage.set('columns', $('#columns').value);
}
$('#columns').addEventListener('change', columns); columns();

async function api(path, body, image = false, signal = undefined) {
  const response = await fetch('./api/' + path, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-Simulator-Board': '1'},
    credentials: 'omit', cache: 'no-store', redirect: 'error', body: JSON.stringify(body), signal
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw Object.assign(new Error(error.error || '요청을 완료하지 못했어요.'), {status: response.status});
  }
  return image ? response.blob() : response.json();
}

async function refresh(announce = true) {
  if (refreshing) return;
  refreshing = true; $('#refresh').disabled = true;
  try {
    const data = await api('devices', {});
    devices = data.devices;
    const ids = new Set(devices.map(device => device.id));
    ordered = [...new Set([...ordered.filter(id => ids.has(id)), ...ids])];
    for (const id of previewing) if (!devices.some(device => device.id === id && device.state === 'Booted')) stopPreview(id);
    lastNotices = data.warnings; render();
    if (announce) status([devices.length + '개 기기', ...lastNotices].join(' · '));
  } catch (error) { status(error.message); }
  finally { refreshing = false; $('#refresh').disabled = false; }
}
async function action(id, value) {
  if (actionBusy) return;
  actionBusy = true; render();
  try {
    const result = await api('action', {id, action: value});
    status(value === 'boot' ? '기기 시작을 요청했어요. 준비되면 새로고침하세요.' :
      `완료 ${result.changed}대${result.failed ? ', 실패 ' + result.failed + '대' : ''}`);
    await refresh(false);
    if (previewing.has(id)) void preview(id);
  } catch (error) { status(error.message); }
  finally { actionBusy = false; render(); }
}
function stopPreview(id) {
  previewing.delete(id);
  pending.delete(id);
  revisions.set(id, (revisions.get(id) || 0) + 1);
  if (active?.id === id) active.controller.abort();
  const src = snapshots.get(id);
  if (src) URL.revokeObjectURL(src);
  snapshots.delete(id);
  const tile = tiles.get(id);
  if (tile) {
    observer?.unobserve(tile.previewBox);
    observed.delete(tile.previewBox);
    tile.image.removeAttribute('src');
  }
  visible.delete(id);
}
function togglePreview(id) {
  if (previewing.has(id)) { stopPreview(id); render(); return; }
  previewing.add(id); render();
  const box = tiles.get(id)?.previewBox;
  if (box) { observed.set(box, id); observer?.observe(box); }
  preview(id);
}
function current(job) {
  return !dismissed && previewing.has(job.id) && (revisions.get(job.id) || 0) === job.revision &&
    (!job.automatic || ($('#live').checked && visible.has(job.id) && !document.hidden));
}
function preview(id, automatic = false) {
  if (dismissed || !previewing.has(id) || (automatic && (!visible.has(id) || pending.size || active))) return;
  const revision = revisions.get(id) || 0;
  if (active?.id === id && active.revision === revision && !active.controller.signal.aborted) return;
  pending.set(id, {id, revision, automatic, deadline: Date.now() + 8000});
  pump();
}
function resumeQueue(delay = 0) {
  if (queueTimer !== null) window.clearTimeout(queueTimer);
  queueTimer = window.setTimeout(() => { queueTimer = null; pump(); }, delay);
}
async function pump() {
  if (dismissed || active || queueTimer !== null || !pending.size) return;
  const [id, job] = pending.entries().next().value;
  pending.delete(id);
  if (!current(job)) { resumeQueue(); return; }
  const controller = new AbortController();
  active = {...job, controller};
  let timedOut = false, retryDelay = 0;
  const timer = window.setTimeout(() => { timedOut = true; controller.abort(); }, 8000);
  try {
    const data = await api('preview', {id}, true, controller.signal);
    if (controller.signal.aborted || !current(job)) return;
    const url = URL.createObjectURL(data);
    const old = snapshots.get(id);
    snapshots.delete(id);
    snapshots.set(id, url);
    const tile = tiles.get(id);
    if (tile) { tile.image.src = url; tile.image.hidden = false; tile.placeholder.hidden = true; }
    if (old) URL.revokeObjectURL(old);
    if (snapshots.size > MAX_RESIDENT_FRAMES) {
      const candidates = [...snapshots.keys()].filter(candidate => candidate !== id);
      const evicted = candidates.find(candidate => !visible.has(candidate)) ?? candidates[0];
      const evictedTile = tiles.get(evicted);
      URL.revokeObjectURL(snapshots.get(evicted));
      snapshots.delete(evicted);
      if (evictedTile) {
        evictedTile.image.removeAttribute('src');
        evictedTile.image.hidden = true;
        evictedTile.placeholder.textContent = '메모리를 아끼기 위해 이전 화면을 비웠어요. 화면 갱신으로 다시 볼 수 있어요.';
        evictedTile.placeholder.hidden = false;
      }
    }
  } catch (error) {
    // Abort may release the browser promise before the previous OS capture releases the global server lock.
    if (error.status === 429 && current(job) && !pending.has(id) && !job.automatic && Date.now() < job.deadline) {
      pending.set(id, job);
      retryDelay = 350;
    } else if (current(job) && (timedOut || !controller.signal.aborted)) {
      const tile = tiles.get(id);
      if (tile && !snapshots.has(id)) tile.placeholder.textContent = '화면을 가져오지 못했어요. 화면 갱신으로 다시 시도하세요.';
      if (!job.automatic) status(timedOut ? '미리보기 응답 시간이 초과됐어요.' : error.message);
    }
  } finally {
    window.clearTimeout(timer);
    active = null;
    if (pending.size) resumeQueue(retryDelay);
  }
}
function move(id, shift) {
  const index = ordered.indexOf(id), target = index + shift;
  if (target < 0 || target >= ordered.length) return;
  [ordered[index], ordered[target]] = [ordered[target], ordered[index]];
  storage.set('order', ordered); render();
  const focus = tiles.get(id)?.element.querySelector(shift < 0 ? '[data-previous]' : '[data-next]');
  if (focus && !focus.disabled) focus.focus();
}
function createTile(device) {
  const element = document.createElement('article'); element.className = 'card';
  const header = document.createElement('div'); header.className = 'card-head';
  const title = document.createElement('h2');
  const dirs = document.createElement('div');
  const left = button('←', () => move(device.id, -1), device.name + ' 앞쪽으로'); left.dataset.previous = '';
  const right = button('→', () => move(device.id, 1), device.name + ' 뒤쪽으로'); right.dataset.next = '';
  dirs.append(left, right); header.append(title, dirs); element.append(header);
  const meta = document.createElement('div'); meta.className = 'card-meta';
  const actions = document.createElement('div'); actions.className = 'card-actions';
  const previewBox = document.createElement('div'); previewBox.className = 'preview';
  const image = document.createElement('img'); image.alt = device.name + ' 미리보기'; image.hidden = true;
  const placeholder = document.createElement('p'); placeholder.textContent = '화면을 가져오는 중이에요.';
  previewBox.append(image, placeholder); element.append(meta, actions, previewBox);
  return {element, title, meta, actions, previewBox, image, placeholder, left, right, signature: ''};
}
function render() {
  document.querySelectorAll('[data-all]').forEach(b => { b.disabled = actionBusy || !devices.some(d => d.state === 'Booted'); });
  const all = new Map(devices.map(d => [d.id, d]));
  for (const [id, tile] of tiles) if (!all.has(id)) { tile.element.remove(); tiles.delete(id); }
  for (const [index, id] of ordered.entries()) {
    const d = all.get(id);
    if (!d) continue;
    if (!tiles.has(id)) tiles.set(id, createTile(d));
    const t = tiles.get(id), running = d.state === 'Booted', chosen = previewing.has(id);
    t.title.textContent = d.name;
    t.meta.textContent = [d.platform === 'ios' ? 'iOS ' + d.os : 'Android', running ? '실행 중' : d.state === 'Shutdown' ? '꺼짐' : d.state, d.dimensions].filter(Boolean).join(' · ');
    t.meta.classList.toggle('online', running);
    t.left.disabled = index === 0; t.right.disabled = index === ordered.length - 1;
    const signature = String([d.state, chosen, actionBusy]);
    if (signature !== t.signature) {
      t.signature = signature;
      t.actions.replaceChildren();
      if (running) {
        t.actions.append(button(chosen ? '미리보기 닫기' : '미리보기', () => togglePreview(id)));
        if (chosen) t.actions.append(button('화면 갱신', () => void preview(id)));
        for (const [label, value] of [['밝게', 'light'], ['어둡게', 'dark']]) {
          const control = button(label, () => void action(id, value)); control.disabled = actionBusy; t.actions.append(control);
        }
        if (d.platform === 'android') {
          const chooser = document.createElement('select');
          chooser.setAttribute('aria-label', 'Android 화면 크기 프리셋'); chooser.disabled = actionBusy;
          for (const [key, label] of [['', '화면 크기 설정'], ['compact','작게 · 720×1280'], ['standard','기본형 · 1080×1920'], ['tall','긴 화면 · 1080×2400'], ['tablet','태블릿 · 1600×2560'], ['reset','기기 기본값 복원']]) {
            const option = document.createElement('option'); option.value = key; option.textContent = label; chooser.append(option);
          }
          chooser.addEventListener('change', () => { const val = chooser.value; chooser.value = ''; if (val) void action(id, val); });
          t.actions.append(chooser);
        }
      } else {
        const boot = button('기기 시작', () => void action(id, 'boot')); boot.disabled = actionBusy || d.state !== 'Shutdown'; t.actions.append(boot);
      }
    }
    if (!chosen) t.placeholder.textContent = '화면을 가져오는 중이에요.';
    t.previewBox.hidden = !chosen; t.image.hidden = !snapshots.has(id); t.placeholder.hidden = snapshots.has(id);
    if (!snapshots.has(id)) t.image.removeAttribute('src');
    if ($('#devices').children[index] !== t.element) $('#devices').insertBefore(t.element, $('#devices').children[index] || null);
  }
}
$('#refresh').addEventListener('click', () => void refresh());
document.querySelectorAll('[data-all]').forEach(b => b.addEventListener('click', () => void action('', b.dataset.all)));
function stopAutomatic() {
  for (const [id, job] of pending) if (job.automatic) pending.delete(id);
  if (active?.automatic) active.controller.abort();
}
$('#live').addEventListener('change', () => { if (!$('#live').checked) stopAutomatic(); });
document.addEventListener('visibilitychange', () => { if (document.hidden) stopAutomatic(); });
window.addEventListener('pagehide', () => {
  dismissed = true;
  for (const id of [...previewing]) stopPreview(id);
  window.clearTimeout(queueTimer); queueTimer = null;
  $('#live').checked = false;
});
window.addEventListener('pageshow', event => {
  if (event.persisted) { dismissed = false; render(); void refresh(false); }
});
if (!observer) $('#live').disabled = true;
window.setInterval(() => {
  if (!$('#live').checked || dismissed || !previewing.size || document.hidden || actionBusy || active || pending.size) return;
  const ids = [...previewing].filter(id => visible.has(id));
  if (ids.length) preview(ids[liveCursor++ % ids.length], true);
}, AUTO_INTERVAL);
void refresh();
