/* Run with macOS JavaScriptCore's jsc. The fixture never accesses a simulator. */
const nodes = {};
const listeners = {};
const intervals = [];
const timers = new Map();
let nextTimer = 0;
let observeCallback;
const check = (condition, message) => { if (!condition) throw new Error(message); };
function fakeNode() {
  return {value: '', checked: false, hidden: false, children: [], dataset: {},
    classList: {toggle() {}},
    addEventListener(type, fn) { this[type] = fn; },
    setAttribute() {}, removeAttribute() {}, remove() {}, focus() {}, querySelector() {},
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    insertBefore(child, next) {
      this.children = this.children.filter(item => item !== child);
      const index = next ? this.children.indexOf(next) : this.children.length;
      this.children.splice(index < 0 ? this.children.length : index, 0, child);
    },
  };
}
globalThis.document = {
  hidden: false,
  querySelector(id) { return nodes[id] ||= fakeNode(); },
  querySelectorAll() { return []; },
  createElement: fakeNode,
  addEventListener(type, fn) { listeners[type] = fn; },
};
globalThis.window = {
  addEventListener(type, fn) { listeners[type] = fn; },
  setTimeout(fn, delay) { timers.set(++nextTimer, {fn, delay}); return nextTimer; },
  clearTimeout(id) { timers.delete(id); },
  setInterval(fn) { intervals.push(fn); },
};
globalThis.localStorage = {getItem() { return null; }, setItem() {}};
globalThis.IntersectionObserver = class {
  constructor(callback) { observeCallback = callback; }
  observe() {}
  unobserve() {}
};
globalThis.AbortController = class {
  constructor() { this.signal = {aborted: false}; }
  abort() { this.signal.aborted = true; this.signal.onAbort?.(); }
};
let screenshots=[];
globalThis.URL = {
  createObjectURL(response) { screenshots.push(response); return response; },
  revokeObjectURL(url) { screenshots = screenshots.filter(source => source !== url); },
};
const calls = [];
const devicesResponse = {ok: true, json: async () => ({devices:[{id:'A',name:'iOS',platform:'ios',state:'Booted'}, {id:'B',name:'Android',platform:'android',state:'Booted'}], warnings:[]})};
globalThis.fetch = (path, options) => {
  if (path.endsWith('/devices')) return Promise.resolve(devicesResponse);
  return new Promise((resolve, reject) => {
    const item = { id: JSON.parse(options.body).id, signal: options.signal, resolve };
    options.signal.onAbort = () => reject(new Error('aborted'));
    calls.push(item);
  });
};
const resolve = (index, data) => calls[index].resolve({ok: true, blob: async () => data});
function advanceQueue() {
  for (const [id, timer] of [...timers]) if (timer.delay < 1000) { timers.delete(id); timer.fn(); }
}
async function tick() { for (let i = 0; i < 12; i++) await Promise.resolve(); }
const source = readFile('web/board.js');
const testing = source + `
return (async () => {
  await tick();
  check(tiles.size === 2, 'fixture should have installed two tiles');
  togglePreview('A'); togglePreview('B');
  check(calls.length === 1 && calls[0].id === 'A', 'only one preview in flight');
  togglePreview('A'); togglePreview('A');
  check(calls[0].signal.aborted, 'dismiss aborts old generation');
  await tick(); advanceQueue();
  check(calls.length === 2 && calls[1].id === 'B', 'distinct selection stays queued');
  resolve(1, 'B first'); await tick(); advanceQueue();
  check(calls.length === 3 && calls[2].id === 'A', 'reopened A requests a new preview');
  resolve(2, 'A fresh'); await tick();
  check(snapshots.get('A') === 'A fresh', 'only new generation renders');
  $('#live').checked = true;
  observeCallback([{target:tiles.get('B').previewBox,isIntersecting:true,intersectionRatio:.8}]);
  intervals[0]();
  check(calls.length === 4 && calls[3].id === 'B', 'automatic polling excludes offscreen A');
  document.hidden = true; listeners.visibilitychange();
  check(calls[3].signal.aborted, 'backgrounding aborts automatic preview');
  await tick(); intervals[0]();
  check(calls.length === 4, 'no hidden polling');
  listeners.pagehide();
  check(screenshots.length === 0 && !$('#live').checked, 'dismiss releases previews and disables live');
  print('Preview queue, rapid reopen, offscreen dismissal and cleanup OK');
})();
`;
let failed;
(new Function(testing))().catch(error => { failed = error; print(error); });
drainMicrotasks();
if (failed) throw failed;
