'use strict';

// Offline checks for compare.html. Run with node --test test_compare.cjs
// The application uses no Node APIs. Canvas decoding is a separate manual check.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const vm = require('node:vm');
const file = fs.readFileSync(path.join(__dirname, 'compare.html'), 'utf8').replace(/\r\n/g, '\n');
const blocks = [...file.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert.equal(blocks.length, 1);
const js = blocks[0][1];
const core = js.slice(js.indexOf('const MAX_BYTES'), js.indexOf('function sheet('));
const {comparePixels, inspectPNG, percent, limits} = vm.runInNewContext(
  core + '\n;({comparePixels,inspectPNG,percent,limits})', {}, {timeout:1000}
);

test('The self-contained file pins its script and permits no remote connections', () => {
  const hash = crypto.createHash('sha256').update(js).digest('base64');
  assert.ok(file.includes("script-src 'sha256-"+hash+"'"));
  assert.ok(file.includes("connect-src 'none'"));
  assert.ok(file.includes("default-src 'none'"));
  assert.ok(file.includes("img-src blob:;"));
  assert.doesNotMatch(file, /<iframe|<form\b|<script [^>]*src|https?:\/\/|on(?:click|change|load)=/i);
  assert.doesNotMatch(js, /fetch\s*\(|WebSocket|XMLHttpRequest|localStorage|sessionStorage|indexedDB|sendBeacon|document.cookie|file.name|innerHTML/);
  new vm.Script(js);
});

function pair(w, h, first = 0, last = 255) {
  const input = new Uint8ClampedArray(w*h*4);
  for (let i=0; i<input.length; i+=4) input.set([first,first,first,255],i);
  const next = input.slice();
  const output = new Uint8ClampedArray(input.length);
  function set(x,y,c,v=last) { next[4*(y*w+x)+c] = v; }
  function run(tolerance=0, top=0, bottom=0) {
    const r = comparePixels(input,next,output,w,h,tolerance,top,bottom);
    return JSON.parse(JSON.stringify(r));
  }
  return {set,run,input,next,output};
}

test('A zero count has no bounding box. A single pixel has area one', () => {
  const {set,run,output} = pair(4,3);
  assert.deepEqual(run(), {count:0,total:12,box:null});
  set(3,2,2,1);
  assert.deepEqual(run(), {count:1,total:12,box:{x:3,y:2,width:1,height:1}});
  assert.deepEqual(Array.from(output.slice(-4)), [214,255,103,255]);
  assert.equal(run(1).count,0);
});

test('Strict per-channel threshold works in both directions and counts a pixel once', () => {
  for (const origin of [0,255]) {
    const {set,run} = pair(256,1,origin);
    for (let x=0; x<256; x++) {
      set(x,0,x%3,Math.abs(origin-x));
      set(x,0,(x+1)%3,Math.abs(origin-x));
    }
    for (let t=0; t<=254; t++) {
      assert.deepEqual(run(t), {count:255-t,total:256,box:{x:t+1,y:0,width:255-t,height:1}});
    }
  }
});

test('Ignore rows from the denominator, keep the original coordinate system', () => {
  const {set,run} = pair(5,6);
  set(0,0,1); set(2,1,2); set(3,4,1); set(4,5,0);
  assert.deepEqual(run(), {count:4,total:30,box:{x:0,y:0,width:5,height:6}});
  assert.deepEqual(run(0,1,1), {count:2,total:20,box:{x:2,y:1,width:2,height:4}});
  assert.deepEqual(run(0,2,2), {count:0,total:10,box:null});
  for (const params of [[0,6,0],[0,0,6],[1,2,4],[0,-1,0],[0,1.5,0],[0,NaN,0],[255],[-1]]) {
    assert.throws(() => run(...params), /bounds/);
  }
  assert.throws(() => comparePixels([], [], [], 1, 1, 0, 0, 0),/format/);
});

test('Never round a real difference to zero or an incomplete change to 100%', () => {
  const show = (count,total=1000000) => percent({count,total});
  assert.equal(show(0),'0%');
  assert.equal(show(1),'<0.01%');
  assert.equal(show(1,3),'33.33%');
  assert.equal(show(999999),'>99.99%');
  assert.equal(show(1000000),'100%');
});

// Structurally sufficient headers for the pre-decode guard, not a PNG decoder.
function container(width, height, tag='IDAT') {
  const data = new ArrayBuffer(58), b = new DataView(data);
  b.setUint32(0,0x89504e47); b.setUint32(4,0x0d0a1a0a);
  b.setUint32(8,13); b.setUint32(12,0x49484452);
  b.setUint32(16,width); b.setUint32(20,height);
  b.setUint32(33,1); b.setUint32(37,Buffer.from(tag).readUInt32BE());
  b.setUint32(50,0x49454e44);
  return data;
}
test('Check dimensions, lengths, animation chunks and the end marker before decode', () => {
  const good=container(2000,3000);
  assert.equal(inspectPNG(good).height,3000);
  for (const [w,h] of [[0,1],[1,0],[4096,4096],[2000,3001],[4097,1],[1,4097],[65535,65535]]) {
    assert.throws(() => inspectPNG(container(w,h)),/dimensions/);
  }
  limits(4096,1);
  assert.throws(() => inspectPNG(new ArrayBuffer(0)),/fileSize/);
  assert.throws(() => inspectPNG(new ArrayBuffer(12*1024*1024+1)),/fileSize/);
  assert.throws(() => inspectPNG(new ArrayBuffer(58)),/format/);
  for (const tag of ['acTL','fcTL','fdAT']) {
    assert.throws(() => inspectPNG(container(1,1,tag)),/animated/);
  }
  for (const tag of ['IHDR','tEXt','IEND']) {
    assert.throws(() => inspectPNG(container(1,1,tag)),/format/);
  }
  for (let i=1; i<58; i++) assert.throws(() => inspectPNG(good.slice(0,i)),/format/);
  new DataView(good).setUint32(33,0xffffffff);
  assert.throws(() => inspectPNG(good),/format/);
});
