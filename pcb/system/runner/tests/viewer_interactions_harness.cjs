'use strict';
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const request = JSON.parse(fs.readFileSync(0, 'utf8'));

function dataKey(name) { return name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase()); }
function matches(node, selector) {
  selector = selector.trim();
  if (!selector) return false;
  const attrs = [...selector.matchAll(/\[([^\]=]+)(?:=["']?([^\]"']*)["']?)?\]/g)];
  let bare = selector.replace(/\[[^\]]*\]/g, '');
  const id = bare.match(/#([\w-]+)/);
  if (id && node.id !== id[1]) return false;
  for (const match of bare.matchAll(/\.([\w-]+)/g)) {
    if (!node.classList.contains(match[1])) return false;
  }
  const tag = bare.match(/^[\w-]+/);
  if (tag && node.tagName !== tag[0].toUpperCase()) return false;
  for (const [, name, value] of attrs) {
    const actual = node.getAttribute(name);
    if (actual === null || (value !== undefined && actual !== value)) return false;
  }
  return true;
}

class FakeEvent {
  constructor(type, props = {}) {
    Object.assign(this, {type, bubbles:true, cancelable:true, defaultPrevented:false,
      button:0, buttons:1, pointerId:1, pointerType:'mouse', clientX:0, clientY:0,
      detail:1, key:'', target:null, currentTarget:null, _stopped:false}, props);
  }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this._stopped = true; }
  stopImmediatePropagation() { this._stopped = this._immediate = true; }
}

class Element {
  constructor(tag, id = '') {
    this.tagName = tag.toUpperCase(); this.id = id; this.children = [];
    this.parentElement = this.parentNode = null; this.listeners = new Map();
    this.dataset = new Proxy({}, {set(target, key, value) { target[key] = String(value); return true; }});
    this.attributes = {}; this._class = ''; this._text = '';
    this.style = {setProperty(name, value) { this[name] = String(value); }};
    this.classList = {
      contains: name => this._class.split(/\s+/).includes(name),
      add: (...names) => { this._class = [...new Set([...this._class.split(/\s+/).filter(Boolean), ...names])].join(' '); },
      remove: (...names) => { this._class = this._class.split(/\s+/).filter(n => !names.includes(n)).join(' '); },
      toggle: (name, force) => { const on = force === undefined ? !this.classList.contains(name) : force;
        this.classList[on ? 'add' : 'remove'](name); return !!on; },
    };
    this.clientWidth = 800; this.clientHeight = 600; this.hidden = false;
    this.complete = true; this.naturalWidth = 1000; this.naturalHeight = 800;
    this.scrollCalls = []; this.capture = new Set(); this._src = '';
    this.value = ''; this.selectionStart = this.selectionEnd = 0;
  }
  set className(value) { this._class = value; }
  get className() { return this._class; }
  get firstElementChild() { return this.children[0] || null; }
  set textContent(value) { this._text = String(value); this.children.forEach(c => {c.parentNode = c.parentElement = null;}); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set innerHTML(value) { if (value !== '') throw new Error('Harness deliberately does not parse arbitrary HTML'); this.textContent = ''; }
  get innerHTML() { return this.textContent; }
  set src(value) { this._src = value; }
  get src() { return this._src; }
  appendChild(child) { if (child.parentNode) child.parentNode.removeChild(child); this.children.push(child); child.parentNode = child.parentElement = this; return child; }
  append(...children) { children.forEach(c => this.appendChild(c)); }
  removeChild(child) { this.children.splice(this.children.indexOf(child), 1); child.parentNode = child.parentElement = null; return child; }
  replaceChildren(...children) { this.textContent = ''; this.append(...children); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  setAttribute(name, value) { value = String(value); this.attributes[name] = value;
    if (name === 'class') this.className = value; else if (name === 'id') this.id = value;
    else if (name.startsWith('data-')) this.dataset[dataKey(name)] = value; }
  getAttribute(name) { if (name === 'class') return this.className;
    if (name === 'id') return this.id || null;
    if (name.startsWith('data-')) return this.dataset[dataKey(name)] === undefined ? null : String(this.dataset[dataKey(name)]);
    return this.attributes[name] === undefined ? null : this.attributes[name]; }
  hasAttribute(name) { return this.getAttribute(name) !== null; }
  removeAttribute(name) { delete this.attributes[name]; if (name === 'src') this._src = ''; }
  matches(selector) { return selector.split(',').some(s => matches(this, s)); }
  closest(selector) { for (let p = this; p; p = p.parentElement) if (p.matches(selector)) return p; return null; }
  querySelectorAll(selector) {
    const descendants = [];
    function walk(node) { node.children.forEach(c => { descendants.push(c); walk(c); }); }
    walk(this);
    return descendants.filter(node => selector.split(',').some(sel => {
      const chain = sel.trim().split(/\s+/); if (!matches(node, chain.pop())) return false;
      let ancestor = node.parentElement;
      while (chain.length) { const want = chain.pop(); while (ancestor && !matches(ancestor, want)) ancestor = ancestor.parentElement;
        if (!ancestor) return false; ancestor = ancestor.parentElement; }
      return true;
    }));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  contains(other) { for (let p = other; p; p = p.parentElement) if (p === this) return true; return false; }
  addEventListener(type, listener) { if (!this.listeners.has(type)) this.listeners.set(type, []); this.listeners.get(type).push(listener); }
  removeEventListener(type, listener) { this.listeners.set(type, (this.listeners.get(type) || []).filter(l => l !== listener)); }
  dispatchEvent(event) {
    if (!event.target) event.target = this;
    for (let node = this; node; node = event.bubbles && !event._stopped ? node.parentElement : null) {
      event.currentTarget = node;
      for (const callback of node.listeners.get(event.type) || []) { callback.call(node, event); if (event._immediate) break; }
    }
    return !event.defaultPrevented;
  }
  click() { this.dispatchEvent(new FakeEvent('click')); }
  focus() { document.activeElement = this; }
  select() { this.focus(); this.selectionStart = 0; this.selectionEnd = this.value.length; }
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
  scrollIntoView(options) { this.scrollCalls.push(options); }
  setPointerCapture(id) { this.capture.add(id); }
  releasePointerCapture(id) { this.capture.delete(id); }
  hasPointerCapture(id) { return this.capture.has(id); }
  getBoundingClientRect() { return {left:20,top:30,width:this.clientWidth,height:this.clientHeight,right:820,bottom:630}; }
}

const document = new Element('document'); document.body = new Element('body'); document.appendChild(document.body);
document.createElement = tag => new Element(tag);
document.createElementNS = (namespace, tag) => { const e = new Element(tag); e.namespaceURI = namespace; return e; };
document.getElementById = id => document.querySelector('#' + id);
document.createTextNode = text => { const n = new Element('text'); n.textContent = text; return n; };
const window = new Element('window');
const clipboardState = {mode:'success', attempts:[], writes:[], legacyCopies:[], prompts:[]};
const navigator = {clipboard:{writeText:async text => {
  clipboardState.attempts.push(text);
  if (clipboardState.mode !== 'success') throw new Error('Clipboard permission denied');
  clipboardState.writes.push(text);
}}};
document.execCommand = command => {
  assert.equal(command, 'copy', 'only the legacy copy fallback is modeled');
  if (clipboardState.mode === 'all-fail') return false;
  const selected = document.activeElement;
  assert(selected, 'legacy copy must select an element');
  clipboardState.legacyCopies.push(selected.value.slice(selected.selectionStart, selected.selectionEnd));
  return true;
};
window.prompt = (message, value) => { clipboardState.prompts.push({message, value}); return null; };
function node(id, parent = document.body, tag = 'div') { const e = new Element(tag, id); parent.appendChild(e); return e; }
const sheetData = node('sheet-data', document.body, 'script');
const dialog = node('vw'); dialog.hidden = true;
['vw-title','vw-purpose','vw-out','vw-in','vw-fit','vw-close'].forEach(id => node(id, dialog, id.startsWith('vw-') && !['vw-title','vw-purpose'].includes(id) ? 'button':'div'));
const layers = node('vw-layers', dialog), components = node('vw-components', layers, 'button'), connections = node('vw-connections', layers, 'button');
node('vw-layer-note', layers);
const stage = node('vw-stage', dialog), pan = node('vw-pan', stage), img = node('vw-img', pan, 'img');
const wireOverlay = document.createElementNS('http://www.w3.org/2000/svg','svg');wireOverlay.id='vw-wire-overlay';pan.appendChild(wireOverlay);
const marks = node('vw-marks', pan), card = node('vw-card', dialog), list = node('vw-list', dialog, 'ol');
node('source-a',document.body,'img').src = 'sheet-a.svg'; node('source-b',document.body,'img').src = 'sheet-b.svg';
const a = {n:1,ref:'U1',value:'ESP32-S3',name:'ESP32-S3 controller module',type:'Microcontroller',mpn:'ESP32-S3-WROOM-1-N16R8',
  what:'Runs the board firmware',why:'Controls the lighting and reads the sensors',
  at:[[22,23,'r'],[67.5,58.5,'r']],boxes:[[20,20,4,6],[65,55,5,7]],lines:[]};
const b = {n:2,ref:'R17',value:'10k',name:'BOOT pull-up resistor',type:'Resistor',mpn:'0402WGF1002TCE',
  what:'BOOT pull-up',why:'Defines normal boot when the button is released',
  at:[[86,67.5,'l']],boxes:[[82,65,8,5]],lines:[]};
const c = {n:3,ref:'TP1',value:'Test pad',what:'USB supply probe',why:'Allows a bench voltage check',
  at:[[5,90,'r']],boxes:[],lines:[]};
const other = {n:1,ref:'U11',value:'GNSS',what:'Satellite receiver',why:'Reports position and timing',at:[[30,40,'r']],boxes:[[28,37,4,6]],lines:[]};
const pin6 = {pin:'6',name:'IO6',net:'LED_DATA_3V3',at:[22,23],segments:[[[22,23],[35,23]],[[35,23],[35,40]]],
  peers:['U8','R25'],peer_names:[{ref:'U8',name:'LED buffer'},{ref:'R25',name:'LED data resistor'}],
  gpio:'GPIO6',role:'LED data output',why:'Carries the pixel data to the strip buffer',status:'connected',note:''};
const unusedPin = {pin:'8',name:'IO8',net:'',at:[22,28],segments:[],peers:[],peer_names:[],gpio:'GPIO8',
  role:'Unused GPIO',why:'Kept available for a future revision',status:'unconnected',note:'Not connected in this circuit'};
const reservedPin = {pin:'27',name:'IO0',net:'BOOT_N',at:[67.5,58.5],segments:[[[67.5,58.5],[80,58.5]]],
  peers:['R17'],peer_names:[{ref:'R17',name:b.name}],gpio:'GPIO0',role:'Boot selection',why:'Selects the startup mode',
  status:'reserved',note:'Strapping pin; not a spare output'};
sheetData.textContent = JSON.stringify([{label:'Controller',purpose:'Core review',img:'source-a',marks:[a,b,c],
  connections:[{ref:'U1',title:'ESP32-S3 connections',pins:[pin6,unusedPin,reservedPin]}]},
  {label:'Navigation',purpose:'Deferred review',img:'source-b',marks:[other]}]);
const openers = [0,1].map(i => { const e=node('open-'+i,document.body,'button'); e.dataset.sheet=String(i); return e; });
let now = 1000;
class ClockDate extends Date { static now() { return now; } }
const timers = [];
vm.runInNewContext(request.script, {document,window,navigator,console,CustomEvent:FakeEvent,Date:ClockDate,
  performance:{now:()=>now},setTimeout:(fn,delay)=>{timers.push({fn,at:now+delay});return timers.length;},
  clearTimeout:()=>{},requestAnimationFrame:fn=>{fn();return 1;},cancelAnimationFrame:()=>{},
  getComputedStyle:()=>({}), Math, Object, Array, JSON, String, Number, isFinite}, {timeout:3000});

function event(target, type, props = {}) { const e=new FakeEvent(type,props); target.dispatchEvent(e); return e; }
function advance(ms) { now += ms; timers.filter(t => t.at <= now).forEach(t => {t.at=Infinity;t.fn();}); }
function open(index=0) { openers[index].click(); assert.equal(dialog.hidden,false); }
function rows() { return list.querySelectorAll('button[data-n]'); }
function row(n) { return rows().find(e => String(e.dataset.n) === String(n)) || rows()[n-1]; }
function buttons(cls,n) { return marks.querySelectorAll('.'+cls).filter(e=>String(e.dataset.n)===String(n)); }
function selected(n) {
  const pressed=rows().filter(e=>e.getAttribute('aria-pressed')==='true');
  assert.equal(pressed.length,1,'one list item must be pressed'); assert.equal(pressed[0],row(n));
  rows().forEach(e=>assert.equal(e.getAttribute('aria-pressed'), e===row(n)?'true':'false'));
  assert(row(n).classList.contains('on') || row(n).parentElement.classList.contains('on'),'selected list row visibly highlighted');
  for(const el of marks.querySelectorAll('.mk,.part-hit')) assert.equal(el.classList.contains('on'),String(el.dataset.n)===String(n),'all units/boxes share selected state');
}
function noSelection() { assert.equal(rows().filter(e=>e.getAttribute('aria-pressed')==='true').length,0); assert.equal(marks.querySelectorAll('.on').length,0); }
function transform() {
  const m=pan.style.transform.match(/translate\(([-.\d]+)px,\s*([-.\d]+)px\)\s*scale\(([-.\d]+)\)/);
  assert(m,'viewer transform must be a finite translate/scale'); const out={x:+m[1],y:+m[2],z:+m[3]};
  Object.values(out).forEach(v=>assert(Number.isFinite(v))); return out;
}
function closeEnough(a,b,message,tolerance=0.01) { assert(Math.abs(a-b)<tolerance,`${message}: ${a} vs ${b}`); }
function centerOf(t,x,y) { closeEnough(t.x+x*t.z,stage.clientWidth/2,'component centered horizontally'); closeEnough(t.y+y*t.z,stage.clientHeight/2,'component centered vertically'); }
// Pointer capture retargets pointerup to the stage; selection must retain the down target.
function tap(target, props={}) { event(target,'pointerdown',{clientX:100,clientY:120,...props}); event(stage,'pointerup',{clientX:100,clientY:120,...props}); event(target,'click',{...props}); }
async function flushCopy() { for (let i=0;i<5;i++) await Promise.resolve(); }
function copyFor(n) { const e=row(n).parentElement.querySelector('.part-copy'); assert(e,'list entry has a sibling copy control'); return e; }
function selectedPin(pin) {
  const wanted='pin-'+pin, chosen=rows().filter(e=>e.getAttribute('aria-pressed')==='true');
  assert.equal(chosen.length,1,'one connection list entry must be selected');
  assert.equal(chosen[0].dataset.n,wanted);
  const hits=marks.querySelectorAll('.pin-hit'); assert(hits.length,'connection view has pin targets');
  hits.forEach(hit=>assert.equal(hit.classList.contains('on'),hit.dataset.n===wanted));
}
function wireHighlights() { return document.querySelectorAll('#vw-wire-overlay .wire-highlight'); }

const tests = {
  list_selection_and_explanations() {
    open(); assert.equal(rows().length,3); [a,b,c].forEach((m,i)=>{assert(rows()[i].textContent.includes(m.what),'row exposes what');assert(rows()[i].textContent.includes(m.why),'row exposes why');});
    row(1).click(); selected(1); assert(card.textContent.includes(a.why)); row(2).click(); selected(2); assert(card.textContent.includes(b.why));
  },
  multi_unit_focus() {
    open(); const initial=transform(); row(1).click(); selected(1); const t=transform(); assert(t.z>initial.z,'list click zooms into the component');
    centerOf(t,450,328); for(const [x,y,w,h] of a.boxes) {assert(t.x+x*10*t.z>=-0.1);assert(t.y+y*8*t.z>=-0.1);assert(t.x+(x+w)*10*t.z<=800.1);assert(t.y+(y+h)*8*t.z<=600.1);}
  },
  marker_and_body_selection() {
    open(); assert.equal(buttons('mk',1).length,2); assert.equal(buttons('part-hit',1).length,2);
    tap(buttons('mk',1)[1]); selected(1); assert(row(1).scrollCalls.length+row(1).parentElement.scrollCalls.length>0,'marker scrolls its list row');
    tap(buttons('part-hit',2)[0]); selected(2); assert(row(2).scrollCalls.length+row(2).parentElement.scrollCalls.length>0,'body scrolls its list row');
    assert(card.textContent.includes(b.ref));
  },
  keyboard_canvas_selection() {
    open(); const before=transform(); const marker=buttons('mk',1)[0];
    event(marker,'click',{detail:1}); noSelection();
    event(marker,'click',{detail:0}); selected(1); assert(card.textContent.includes(a.why));
    assert.deepEqual(transform(),before,'keyboard canvas activation preserves current view');
    event(buttons('part-hit',2)[0],'click',{detail:0}); selected(2);
  },
  right_button_pan() {
    open(); const before=transform(); const target=buttons('part-hit',1)[0];
    const down=event(target,'pointerdown',{pointerId:7,button:2,buttons:2,clientX:100,clientY:100});
    event(stage,'pointermove',{pointerId:7,button:2,buttons:2,clientX:155,clientY:130});
    event(stage,'pointerup',{pointerId:7,button:2,buttons:0,clientX:155,clientY:130});
    const after=transform(); closeEnough(after.x-before.x,55,'right drag pans x');closeEnough(after.y-before.y,30,'right drag pans y');closeEnough(after.z,before.z,'pan preserves zoom');
    assert(event(target,'contextmenu',{button:2}).defaultPrevented,'native context menu must be suppressed'); noSelection();
  },
  drag_is_not_selection() {
    open(); const target=buttons('part-hit',2)[0], before=transform();
    event(target,'pointerdown',{pointerId:4,clientX:110,clientY:100}); event(stage,'pointermove',{pointerId:4,clientX:160,clientY:130});
    event(target,'pointerup',{pointerId:4,clientX:160,clientY:130}); event(target,'click'); noSelection();
    assert.notEqual(transform().x,before.x,'left drag pans'); advance(1000); tap(target); selected(2);
  },
  pinch_is_not_selection() {
    open(); const target=buttons('part-hit',1)[0], initial=transform();
    event(target,'pointerdown',{pointerId:4,pointerType:'touch',clientX:110,clientY:100});
    event(target,'pointerdown',{pointerId:5,pointerType:'touch',clientX:210,clientY:100});
    event(stage,'pointermove',{pointerId:5,pointerType:'touch',clientX:240,clientY:100});
    event(stage,'pointermove',{pointerId:5,pointerType:'touch',clientX:270,clientY:100});
    event(target,'pointerup',{pointerId:4,pointerType:'touch',clientX:110,clientY:100});
    event(target,'pointerup',{pointerId:5,pointerType:'touch',clientX:270,clientY:100}); event(target,'click'); noSelection();
    assert(transform().z>initial.z,'moving touch pointers apart zooms the view');
    advance(1000);tap(target,{pointerType:'touch'});selected(1);
  },
  cancel_is_not_selection() {
    open(); const target=buttons('part-hit',2)[0];
    event(target,'pointerdown',{pointerId:4,pointerType:'touch',clientX:110,clientY:100});
    event(stage,'pointercancel',{pointerId:4,pointerType:'touch',clientX:110,clientY:100});
    event(target,'click'); noSelection(); assert(!stage.hasPointerCapture(4),'canceled gesture releases capture');
    const before=transform(); event(stage,'pointermove',{pointerId:4,pointerType:'touch',clientX:160,clientY:140});
    assert.deepEqual(transform(),before,'canceled pointer cannot pan'); tap(target,{pointerType:'touch'}); selected(2);
  },
  sheet_switch_resets_state() {
    open();row(2).click();selected(2);event(stage,'pointerdown',{pointerId:9,clientX:10,clientY:10});
    event(stage,'pointermove',{pointerId:9,clientX:25,clientY:20});document.getElementById('vw-close').click();
    assert.equal(dialog.hidden,true);assert(!stage.hasPointerCapture(9),'close releases old pointer capture');
    open(1);assert.equal(rows().length,1);assert.equal(marks.querySelectorAll('.mk').length,1);noSelection();
    assert(!card.textContent.includes(b.why),'old selection card cleared');const fitted=transform();
    event(stage,'pointermove',{pointerId:9,clientX:200,clientY:200});assert.deepEqual(transform(),fitted,'old gesture cannot pan new sheet');
    tap(buttons('part-hit',1)[0]);selected(1);assert(card.textContent.includes(other.ref),'new sheet can select immediately');
    document.getElementById('vw-close').click();open();noSelection();closeEnough(transform().z,0.75,'reopening refits sheet');
  },
  marker_only_focus() {
    open();row(3).click();selected(3);centerOf(transform(),50,720);assert(transform().z<=8,'point-only focus respects zoom cap');assert(card.textContent.includes(c.why));
  },
  readable_names_and_copy_controls() {
    open();
    for (const m of [a,b]) {
      assert(row(m.n).textContent.includes(m.name),'list shows a readable part name');
      assert(row(m.n).textContent.includes(m.type),'list identifies the component type');
      assert.equal(row(m.n).querySelector('button'),null,'copy button must not be nested inside selection button');
      assert.equal(copyFor(m.n).dataset.copy,m.mpn,'copy control retains the exact manufacturer part number');
    }
    row(1).click();selected(1);
    assert(card.textContent.includes(a.name),'selection card shows the readable name');
    assert(card.textContent.includes(a.type),'selection card shows the component type');
    assert(card.querySelector('.part-copy'),'selected-part card also provides copy');
  },
  async copy_name_success() {
    open();const copy=copyFor(1);copy.click();await flushCopy();
    assert.deepEqual(clipboardState.writes,[a.mpn],'copy uses exact MPN without list index or explanatory prose');
    assert.equal(clipboardState.legacyCopies.length,0,'modern clipboard success needs no fallback');
    assert(copy.textContent.includes('Copied'),'success feedback follows actual clipboard completion');
    noSelection();
    row(2).click();const cardCopy=card.querySelector('.part-copy');assert(cardCopy);cardCopy.click();await flushCopy();
    assert.equal(clipboardState.writes[1],b.mpn,'card copy follows current selection');selected(2);
  },
  async copy_fallback_success() {
    clipboardState.mode='modern-fail';open();const copy=copyFor(2);copy.click();await flushCopy();
    assert.deepEqual(clipboardState.attempts,[b.mpn]);assert.equal(clipboardState.writes.length,0);
    assert.deepEqual(clipboardState.legacyCopies,[b.mpn],'permission rejection falls back to selected textarea copy');
    assert(copy.textContent.includes('Copied'));assert.equal(document.querySelector('textarea'),null,'temporary clipboard element is removed');noSelection();
  },
  async copy_failure_feedback() {
    clipboardState.mode='all-fail';open();const copy=copyFor(1);copy.click();await flushCopy();
    assert.equal(clipboardState.writes.length,0);assert.equal(clipboardState.legacyCopies.length,0);
    assert(copy.textContent.includes('Copy unavailable'),'failure must not falsely report Copied');
    assert.equal(document.querySelector('textarea'),null,'failed fallback leaves no temporary control behind');noSelection();
  },
  async copy_without_mpn() {
    open();const copy=copyFor(3);copy.click();await flushCopy();
    assert.deepEqual(clipboardState.writes,[c.value],'part without MPN copies its visible value');noSelection();
  },
  connection_layer_switch_and_return() {
    open();row(2).click();selected(2);
    event(stage,'pointerdown',{pointerId:91,clientX:100,clientY:100});connections.click();
    assert(!stage.hasPointerCapture(91),'switching layers cancels the old canvas gesture');
    assert.equal(connections.getAttribute('aria-pressed'),'true');assert.equal(components.getAttribute('aria-pressed'),'false');
    assert(rows().every(e=>e.dataset.n.startsWith('pin-')),'connection layer replaces component list');
    assert.equal(rows().length,3);assert.equal(marks.querySelectorAll('.pin-hit').length,3);
    assert.equal(rows().filter(e=>e.getAttribute('aria-pressed')==='true').length,0,'layer switch clears component selection');
    assert(!card.textContent.includes(b.why),'old component explanation does not survive layer change');
    const t=transform();centerOf(t,450,328);
    row('pin-6').click();selectedPin('6');
    assert(card.textContent.includes(pin6.gpio));assert(card.textContent.includes(pin6.net));
    assert(card.textContent.includes('LED buffer'),'connection explains its named destination');
    assert(wireHighlights().length,'selected pin highlights its native wire geometry');
    assert.deepEqual(wireHighlights().map(line=>[
      [+line.getAttribute('x1'),+line.getAttribute('y1')],[+line.getAttribute('x2'),+line.getAttribute('y2')],
    ]),pin6.segments,'highlight preserves the supplied native wire coordinates');
    assert(wireHighlights().every(line=>line.namespaceURI==='http://www.w3.org/2000/svg'),'wire highlights are actual SVG elements');
    components.click();assert.equal(components.getAttribute('aria-pressed'),'true');assert.equal(rows().length,3);
    assert(rows().every(e=>!e.dataset.n.startsWith('pin-')));noSelection();assert.equal(wireHighlights().length,0);
    row(2).click();selected(2);
  },
  connection_pin_selection_and_empty_net() {
    open();connections.click();
    const pinTarget=marks.querySelector('.pin-hit[data-n="pin-6"]');assert(pinTarget);tap(pinTarget);selectedPin('6');
    assert(row('pin-6').scrollCalls.length+row('pin-6').parentElement.scrollCalls.length>0,'pin click reveals matching list entry');
    assert(wireHighlights().length);
    row('pin-8').click();selectedPin('8');assert.equal(wireHighlights().length,0,'unconnected pin clears previous wire highlights');
    assert(card.textContent.includes(unusedPin.note),'unconnected pin is explained explicitly');
    const before=transform();event(marks.querySelector('.pin-hit[data-n="pin-27"]'),'click',{detail:0});
    selectedPin('27');assert.deepEqual(transform(),before,'keyboard pin activation preserves the current canvas view');
    assert(card.textContent.includes(reservedPin.note),'reserved pin is not presented as a spare');
    assert(wireHighlights().length);
  },
  connection_layer_reopen_defaults_and_unavailable_sheet() {
    open();connections.click();row('pin-6').click();document.getElementById('vw-close').click();open();
    assert.equal(components.getAttribute('aria-pressed'),'true','normal reopen defaults to components');noSelection();
    assert.equal(wireHighlights().length,0);document.getElementById('vw-close').click();
    openers[0].dataset.layer='U1';open();assert.equal(connections.getAttribute('aria-pressed'),'true','explicit MCU opener opens its connection layer');
    document.getElementById('vw-close').click();open(1);
    assert(layers.hidden || connections.hidden || connections.disabled,'sheet without connection metadata does not offer a functioning connection layer');
    assert.equal(rows().length,1);assert.equal(marks.querySelectorAll('.pin-hit').length,0);assert.equal(wireHighlights().length,0);noSelection();
  },
};
async function run() {
  assert(tests[request.case], 'unknown test');
  await tests[request.case]();
  console.log('PASS '+request.case);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
