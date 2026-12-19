/* Shared, dependency-free inventory schema and immutable operations. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.InventoryLibrary = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const MATERIALS = Object.freeze([
    'PLA',
    'PETG',
    'TPU',
    'ABS',
    'ASA',
    'Wood',
    'PCTG',
    'PVA',
    'Unknown',
  ]);
  const USES = Object.freeze(['standard', 'preview', 'support', 'unknown']);
  const TEXT_FIELDS = ['brand', 'variant', 'colour', 'code', 'source', 'note'];
  const ITEM_FIELDS = [
    ...TEXT_FIELDS,
    'id',
    'material',
    'hex',
    'quantity',
    'possibleExtra',
    'nominalG',
    'remainingG',
    'use',
  ];
  const MAX_BYTES = 1048576,
    MAX_API_BYTES = MAX_BYTES * 8 + 65536,
    MAX_ITEMS = 1000;
  const fail = (message) => {
    throw new Error(message);
  };
  const object = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  const keys = (v, expected) =>
    object(v) &&
    Object.keys(v).length === expected.length &&
    expected.every((k) => Object.prototype.hasOwnProperty.call(v, k));
  const text = (v) =>
    typeof v === 'string' && [...v].length <= 2000 && !/[\u0000-\u001f\u007f]/u.test(v);
  const grams = (v) => v === null || (typeof v === 'number' && Number.isFinite(v) && v >= 0);
  const bytes = (s) => new TextEncoder().encode(s).length;
  function empty() {
    return { version: 1, items: [], palette: [] };
  }
  function validate(value) {
    if (
      !keys(value, ['version', 'items', 'palette']) ||
      value.version !== 1 ||
      !Array.isArray(value.items) ||
      value.items.length > MAX_ITEMS ||
      !Array.isArray(value.palette) ||
      ![0, 4].includes(value.palette.length)
    )
      fail('Invalid library structure');
    const ids = new Set();
    let totalQuantity = 0,
      totalPossible = 0;
    const items = value.items.map((item) => {
      if (
        !keys(item, ITEM_FIELDS) ||
        typeof item.id !== 'string' ||
        !/^f[0-9]{2,4}$/.test(item.id) ||
        ids.has(item.id)
      )
        fail('Invalid or duplicate item ID');
      if (!TEXT_FIELDS.every((k) => text(item[k])))
        fail('Text must be single-line and at most 2,000 characters');
      if (!MATERIALS.includes(item.material) || !USES.includes(item.use))
        fail('Choose a valid material and use');
      if (typeof item.hex !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(item.hex))
        fail('Colour must be a six-digit hex value');
      if (
        !Number.isSafeInteger(item.quantity) ||
        item.quantity < 1 ||
        !Number.isSafeInteger(item.possibleExtra) ||
        item.possibleExtra < 0
      )
        fail('Quantities must be whole numbers; confirmed quantity starts at one');
      if (!grams(item.nominalG) || !grams(item.remainingG))
        fail('Weights must be positive numbers, zero, or unknown');
      totalQuantity += item.quantity;
      totalPossible += item.possibleExtra;
      if (!Number.isSafeInteger(totalQuantity) || !Number.isSafeInteger(totalPossible))
        fail('Combined quantities exceed the supported range');
      ids.add(item.id);
      return Object.fromEntries(ITEM_FIELDS.map((k) => [k, item[k]]));
    });
    if (!value.palette.every((id) => typeof id === 'string' && ids.has(id)))
      fail('Palette references an item outside the library');
    const library = { version: 1, items, palette: [...value.palette] };
    if (bytes(JSON.stringify(library)) > MAX_BYTES) fail('Library exceeds the 1 MB limit');
    return library;
  }
  function parseJSON(source, maxBytes = MAX_BYTES) {
    if (
      !Number.isSafeInteger(maxBytes) ||
      maxBytes < 1 ||
      maxBytes > MAX_API_BYTES ||
      typeof source !== 'string' ||
      bytes(source) > maxBytes
    )
      fail('JSON exceeds the supported byte limit');
    let i = 0;
    const ws = () => {
      while (/[ \t\r\n]/.test(source[i] || 'x')) i++;
    };
    function string() {
      const start = i++;
      while (i < source.length) {
        if (source[i] === '\\') {
          i += 2;
          continue;
        }
        if (source[i++] === '"') {
          try {
            return JSON.parse(source.slice(start, i));
          } catch {
            fail('Invalid JSON string');
          }
        }
      }
      fail('Unclosed JSON string');
    }
    function value(depth) {
      if (depth > 32) fail('JSON is nested too deeply');
      ws();
      const c = source[i];
      if (c === '"') return string();
      if (c === '{') {
        i++;
        const out = Object.create(null),
          seen = new Set();
        ws();
        if (source[i] === '}') {
          i++;
          return out;
        }
        while (true) {
          ws();
          if (source[i] !== '"') fail('Expected a JSON field');
          const k = string();
          if (seen.has(k)) fail('Duplicate JSON field');
          seen.add(k);
          ws();
          if (source[i++] !== ':') fail('Expected a colon');
          out[k] = value(depth + 1);
          ws();
          const end = source[i++];
          if (end === '}') return out;
          if (end !== ',') fail('Expected a comma');
        }
      }
      if (c === '[') {
        i++;
        const out = [];
        ws();
        if (source[i] === ']') {
          i++;
          return out;
        }
        while (true) {
          out.push(value(depth + 1));
          ws();
          const end = source[i++];
          if (end === ']') return out;
          if (end !== ',') fail('Expected a comma');
        }
      }
      for (const [word, result] of [
        ['true', true],
        ['false', false],
        ['null', null],
      ])
        if (source.slice(i, i + word.length) === word) {
          i += word.length;
          return result;
        }
      const match = source.slice(i).match(/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/);
      if (!match) fail('Invalid JSON value');
      i += match[0].length;
      const n = Number(match[0]);
      if (!Number.isFinite(n)) fail('JSON number is not finite');
      return n;
    }
    const result = value(0);
    ws();
    if (i !== source.length) fail('Unexpected text after JSON');
    return result;
  }
  function parse(source) {
    return validate(parseJSON(source));
  }
  function envelope(value) {
    if (
      !keys(value, ['revision', 'library']) ||
      typeof value.revision !== 'string' ||
      !value.revision ||
      value.revision.length > 2000 ||
      !text(value.revision)
    )
      fail('Invalid library response');
    return { revision: value.revision, library: validate(value.library) };
  }
  function parseEnvelope(source) {
    return envelope(parseJSON(source, MAX_API_BYTES));
  }
  function nextId(library) {
    const value = validate(library),
      ids = new Set(value.items.map((i) => i.id));
    for (let n = 1; n <= 9999; n++) {
      const id = 'f' + String(n).padStart(2, '0');
      if (!ids.has(id)) return id;
    }
    fail('No item IDs available');
  }
  function createItem(library, fields = {}) {
    const item = {
      id: nextId(library),
      brand: '',
      variant: '',
      colour: '',
      code: '',
      source: '',
      note: '',
      material: 'Unknown',
      hex: '#b8c0b3',
      quantity: 1,
      possibleExtra: 0,
      nominalG: null,
      remainingG: null,
      use: 'unknown',
      ...fields,
    };
    return validate({ version: 1, items: [item], palette: [] }).items[0];
  }
  function upsert(library, item) {
    const value = validate(library),
      index = value.items.findIndex((i) => i.id === item.id);
    if (index < 0) value.items.push(item);
    else value.items[index] = item;
    return validate(value);
  }
  function remove(library, id, options = {}) {
    const value = validate(library);
    if (!value.items.some((i) => i.id === id)) fail('Item not found');
    if (value.palette.includes(id)) {
      if (!options.clearPalette) fail('Item is used in the palette');
      value.palette = [];
    }
    value.items = value.items.filter((i) => i.id !== id);
    return validate(value);
  }
  function setPalette(library, ids) {
    const value = validate(library);
    value.palette = [...ids];
    return validate(value);
  }
  function needsReview(item) {
    return (
      item.material === 'Unknown' ||
      item.use === 'unknown' ||
      !item.colour.trim() ||
      !item.brand.trim() ||
      item.possibleExtra > 0
    );
  }
  function stats(library) {
    const value = validate(library);
    return {
      items: value.items.length,
      quantity: value.items.reduce((n, i) => n + i.quantity, 0),
      possibleExtra: value.items.reduce((n, i) => n + i.possibleExtra, 0),
      review: value.items.filter(needsReview).length,
    };
  }
  /* Tab state decisions. Pure: the page passes plain values, no DOM. */
  function hasUnsavedEdits(state) {
    return !state.api && (state.libraryJson !== state.keptSnapshot || !!state.browserStale);
  }
  // A recovery copy holds edits when restoring it would bring back something not in the loaded copy.
  function recoveryHoldsEdits(recovery, loadedJson) {
    if (!recovery) return false;
    return (
      JSON.stringify(recovery.library) !== loadedJson ||
      (!!recovery.editor && JSON.stringify(recovery.editor.entries) !== recovery.editor.baseline)
    );
  }
  // Restoring replaces the tab, so ask when the tab changed since the reload.
  function restoreNeedsConfirm(state) {
    return !!state.recovery && (state.libraryJson !== state.keptSnapshot || !!state.editorDirty);
  }
  function needsUnloadGuard(state) {
    return (
      hasUnsavedEdits(state) ||
      !!state.editorDirty ||
      (!!state.recovery && !!state.recovery.unsaved)
    );
  }
  function saveNeedsReplaceConfirm(state) {
    return !!state.browserUnreadable || (state.browserCopy !== null && state.browserCopy !== state.data);
  }
  function storageStatus(state) {
    const unsaved = hasUnsavedEdits(state);
    if (state.api)
      return {
        mode: 'Connected server',
        text: !state.ready
          ? 'Library unavailable. Reload to reconnect.'
          : state.blocked
            ? 'Save blocked. Reload the latest library.'
            : 'Saved to the connected server.',
      };
    return {
      mode: unsaved
        ? 'Unsaved changes'
        : state.browserUnreadable
          ? 'Unreadable browser copy'
          : state.browserCopy
            ? 'Browser copy'
            : 'This tab',
      text: state.browserUnreadable
        ? 'Browser copy is unreadable. Import a backup or save a new browser copy.'
        : unsaved
          ? 'Unsaved changes. Save a browser copy or request a JSON backup.'
          : state.browserCopy
            ? 'Browser copy is current.'
            : 'Edits stay in this tab until you save a browser copy or a JSON backup.',
    };
  }
  return Object.freeze({
    hasUnsavedEdits,
    recoveryHoldsEdits,
    restoreNeedsConfirm,
    needsUnloadGuard,
    saveNeedsReplaceConfirm,
    storageStatus,
    MATERIALS,
    USES,
    MAX_BYTES,
    MAX_API_BYTES,
    MAX_ITEMS,
    empty,
    validate,
    parseJSON,
    parse,
    envelope,
    parseEnvelope,
    nextId,
    createItem,
    upsert,
    remove,
    setPalette,
    needsReview,
    stats,
  });
});
