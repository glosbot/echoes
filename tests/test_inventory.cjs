// Run from the project root with node --test tests/test_inventory.cjs.
const test = require('node:test');
const assert = require('node:assert/strict');
const inventory = require('../docs/inventory/library.js');

function fixture() {
  const empty = inventory.empty();
  const row = inventory.createItem(empty, {
    brand: 'Example',
    material: 'PLA',
    variant: 'Satin',
    colour: 'Orchid',
    hex: '#87589f',
    code: '000X',
    quantity: 2,
    possibleExtra: 1,
    use: 'standard',
  });
  return inventory.upsert(empty, row);
}

test('fresh libraries are independent, empty and ready for a first entry', () => {
  const first = inventory.empty();
  assert.deepEqual(first, { version: 1, items: [], palette: [] });
  first.items.push(inventory.createItem(first));
  assert.deepEqual(inventory.stats(inventory.empty()), {
    items: 0,
    quantity: 0,
    possibleExtra: 0,
    review: 0,
  });
  assert.equal(inventory.needsReview(first.items[0]), true);
});

test('edits preserve IDs, distinct materials, unknown vs zero and confirmed counts', () => {
  const original = fixture();
  const revised = inventory.upsert(original, { ...original.items[0], remainingG: 0, possibleExtra: 0 });
  const another = inventory.createItem(revised, { ...pickColour(revised), material: 'ABS' });
  function pickColour(lib) {
    const { colour, hex } = lib.items[0];
    return { colour, hex };
  }
  const next = inventory.upsert(revised, another);
  assert.equal(original.items[0].remainingG, null);
  assert.equal(next.items[0].remainingG, 0);
  assert.equal(original.items[0].id, next.items[0].id);
  assert.notEqual(next.items[0].id, another.id);
  assert.deepEqual(inventory.stats(original), { items: 1, quantity: 2, possibleExtra: 1, review: 1 });
  assert.deepEqual(inventory.stats(next), { items: 2, quantity: 3, possibleExtra: 0, review: 1 });
  assert.deepEqual(inventory.remove(next, another.id), revised);
});

test('backups preserve colour, code, quantities and palette references', () => {
  const lib = fixture(),
    id = lib.items[0].id;
  const ready = inventory.setPalette(lib, [id, id, id, id]);
  assert.deepEqual(inventory.parse(JSON.stringify(ready)), ready);
  assert.deepEqual(inventory.envelope({ library: ready, revision: 'v1' }).library, ready);
  assert.throws(() => inventory.setPalette(lib, [id, id, id, 'f99']));
  assert.throws(() => inventory.setPalette(lib, [id]));
  assert.throws(() => inventory.remove(ready, id));
  assert.deepEqual(inventory.remove(ready, id, { clearPalette: true }), inventory.empty());
});

test('reject malformed imports without mutating current data', () => {
  const lib = fixture(),
    snapshot = JSON.stringify(lib),
    row = lib.items[0];
  for (const change of [
    { id: '../' },
    { hex: 'red' },
    { material: 'Other' },
    { use: null },
    { brand: 'one\ntwo' },
    { note: 'x'.repeat(2001) },
    { extra: true },
    { nominalG: -1 },
    { remainingG: Infinity },
    { possibleExtra: -1 },
    { quantity: 1.5 },
    { quantity: 0 },
    { quantity: 2 ** 54 },
  ])
    assert.throws(() => inventory.upsert(lib, { ...row, ...change }));
  for (const text of [
    snapshot + 'x',
    '{"version":1,"vers\u0069on":1,"items":[],"palette":[]}',
    '{"constructor":1}',
    '{"__proto__":{},"version":1,"items":[],"palette":[]}',
    '{"version":1e999,"items":[],"palette":[]}',
    ' '.repeat(inventory.MAX_BYTES + 1),
    JSON.stringify({ ...lib, version: 2 }),
    JSON.stringify({ ...lib, items: [row, row] }),
  ])
    assert.throws(() => inventory.parse(text));
  assert.equal(JSON.stringify(lib), snapshot);
});

test('accept exactly one MiB, reject one byte more and unsafe totals', () => {
  const lib = fixture();
  const sample = lib.items[0];
  lib.items = Array.from({ length: 500 }, (_, n) => ({ ...sample, id: 'f' + (1000 + n) }));
  let budget = inventory.MAX_BYTES - Buffer.byteLength(JSON.stringify(lib));
  for (const row of lib.items) {
    const length = Math.min(budget, 2000);
    row.note = 'a'.repeat(length);
    budget -= length;
  }
  assert.equal(budget, 0);
  const compact = JSON.stringify(lib);
  assert.equal(Buffer.byteLength(compact), inventory.MAX_BYTES);
  assert.deepEqual(inventory.parse(compact), lib);
  const wrapped = JSON.stringify({ revision: 'r1', library: lib });
  assert.deepEqual(inventory.parseEnvelope(wrapped).library, lib);
  assert.throws(() => inventory.parse(wrapped));
  assert.throws(() => inventory.parse(compact + ' '));
  const unsafe = { ...sample, quantity: Number.MAX_SAFE_INTEGER };
  assert.throws(() => inventory.validate({ ...lib, items: [unsafe, { ...sample, id: 'f02' }] }));
});

test('shipped page is standalone, offline and starts empty', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const dir = path.join(__dirname, '..', 'docs', 'inventory');
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
  const root = html.match(/<html\b[^>]*>/i);
  assert.ok(root, 'index.html has no <html> element');
  assert.doesNotMatch(root[0], /data-library-api/i);
  const files = fs.readdirSync(dir).filter((name) => /\.(html|css|js)$/.test(name));
  assert.ok(files.includes('index.html') && files.includes('library.js'));
  for (const name of files) {
    const text = fs.readFileSync(path.join(dir, name), 'utf8');
    const urls = (text.match(/https?:\/\/[^\s"'`)<>]*/gi) || []).filter(
      (url) => url !== 'http://www.w3.org/2000/svg',
    );
    assert.deepEqual(urls, [], name + ' references an external URL');
  }
  assert.equal(inventory.empty().items.length, 0);
  assert.equal(inventory.empty().palette.length, 0);
});

// Tab state: what the page sees after another tab saved and this tab reloaded the browser copy.
function afterReload(previous, loaded, editor = null) {
  const recovery = { library: previous, editor };
  recovery.unsaved = inventory.recoveryHoldsEdits(recovery, JSON.stringify(loaded));
  return {
    api: null,
    ready: true,
    blocked: false,
    libraryJson: JSON.stringify(loaded),
    keptSnapshot: JSON.stringify(loaded),
    browserStale: false,
    browserCopy: JSON.stringify(loaded),
    browserUnreadable: false,
    editorDirty: false,
    recovery,
  };
}

test('restore asks first when the tab changed after a reload', () => {
  const loaded = fixture();
  const previous = inventory.upsert(loaded, inventory.createItem(loaded, { colour: 'Mine' }));
  const state = afterReload(previous, loaded);
  assert.equal(inventory.restoreNeedsConfirm(state), false);
  const added = inventory.upsert(loaded, inventory.createItem(loaded, { colour: 'New spool' }));
  const edited = { ...state, libraryJson: JSON.stringify(added) };
  assert.equal(inventory.restoreNeedsConfirm(edited), true);
  assert.equal(inventory.restoreNeedsConfirm({ ...state, editorDirty: true }), true);
  assert.equal(inventory.restoreNeedsConfirm({ ...edited, recovery: null }), false);
});

test('unload guard covers an unrestored recovery copy with unsaved edits', () => {
  const loaded = fixture();
  const previous = inventory.upsert(loaded, inventory.createItem(loaded, { colour: 'Mine' }));
  const state = afterReload(previous, loaded);
  assert.equal(inventory.hasUnsavedEdits(state), false);
  assert.equal(state.recovery.unsaved, true);
  assert.equal(inventory.needsUnloadGuard(state), true);
  assert.equal(inventory.needsUnloadGuard({ ...state, recovery: null }), false);
  const same = afterReload(loaded, loaded);
  assert.equal(same.recovery.unsaved, false);
  assert.equal(inventory.needsUnloadGuard(same), false);
  const entries = [['colour', 'Half typed']];
  const draft = afterReload(loaded, loaded, { entries, baseline: JSON.stringify([['colour', '']]) });
  assert.equal(draft.recovery.unsaved, true);
  assert.equal(inventory.needsUnloadGuard(draft), true);
  assert.equal(inventory.needsUnloadGuard({ ...same, recovery: null, editorDirty: true }), true);
  assert.equal(inventory.needsUnloadGuard({ ...same, recovery: null, browserStale: true }), true);
});

test('unreadable browser copy is reported, never shown as current', () => {
  const empty = JSON.stringify(inventory.empty());
  const state = {
    api: null,
    ready: true,
    blocked: false,
    libraryJson: empty,
    keptSnapshot: empty,
    browserStale: false,
    browserCopy: null,
    browserUnreadable: true,
    editorDirty: false,
    recovery: null,
  };
  const status = inventory.storageStatus(state);
  assert.match(status.text, /unreadable/i);
  assert.doesNotMatch(status.text, /current/i);
  assert.equal(status.mode, 'Unreadable browser copy');
  assert.match(inventory.storageStatus({ ...state, libraryJson: '{}' }).text, /unreadable/i);
  assert.equal(inventory.saveNeedsReplaceConfirm({ browserCopy: null, browserUnreadable: true, data: empty }), true);
  const saved = { ...state, browserUnreadable: false, browserCopy: empty };
  assert.equal(inventory.saveNeedsReplaceConfirm({ ...saved, data: empty }), false);
  assert.equal(inventory.storageStatus(saved).text, 'Browser copy is current.');
  assert.equal(inventory.saveNeedsReplaceConfirm({ browserCopy: null, browserUnreadable: false, data: empty }), false);
  assert.equal(inventory.saveNeedsReplaceConfirm({ browserCopy: empty, browserUnreadable: false, data: '{}' }), true);
});
