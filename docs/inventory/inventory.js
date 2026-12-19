/* Local-first interface. A server is used only when the host explicitly opts in. */
(function () {
  'use strict';
  const L = window.InventoryLibrary,
    $ = (s) => document.querySelector(s),
    esc = (v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
      );
  const STORAGE_KEY = 'echoes.inventory.library.v1';
  const FIELDS = [
    'brand',
    'variant',
    'colour',
    'hex',
    'code',
    'source',
    'note',
    'material',
    'use',
    'quantity',
    'possibleExtra',
    'nominalG',
    'remainingG',
  ];
  let library = L.empty(),
    revision = '',
    api = null,
    ready = false,
    busy = false,
    blocked = false,
    reviewOnly = false,
    editingId = null,
    isNew = false,
    formBaseline = '',
    browserCopy = null,
    keptSnapshot = JSON.stringify(L.empty()),
    browserObserved = undefined,
    browserStale = false,
    browserUnreadable = false,
    tabRecovery = null,
    confirmResolve = null,
    toastTimer;
  function message(text, reload = false) {
    $('#noticeText').textContent = text;
    $('#notice').hidden = !text;
    $('#reloadButton').hidden = !reload;
  }
  function toast(text) {
    clearTimeout(toastTimer);
    $('#toast').textContent = text;
    $('#toast').classList.add('show');
    toastTimer = setTimeout(() => $('#toast').classList.remove('show'), 2800);
  }
  function label(item) {
    return item.colour.trim() || 'Unnamed colour';
  }
  function meta(item) {
    return [
      item.brand,
      item.variant.toUpperCase().includes(item.material.toUpperCase())
        ? item.variant
        : [item.variant, item.material].filter(Boolean).join(' · '),
    ]
      .filter(Boolean)
      .join(' · ');
  }
  function spool(item) {
    const strands = Array.from(
      { length: 14 },
      (_, n) => `<ellipse cx="${61 + n * 4.1}" cy="80" rx="8" ry="43"/>`,
    ).join('');
    return `<svg class="spool-visual" viewBox="0 0 180 160" aria-hidden="true"><defs><linearGradient id="rim-${item.id}" x1="0" x2="1"><stop stop-color="#e9ebf0"/><stop offset=".6" stop-color="#ffffff"/><stop offset="1" stop-color="#c4c9d4"/></linearGradient></defs><ellipse class="spool-shadow" cx="92" cy="144" rx="59" ry="7" fill="#000" opacity=".1"/><g class="spool-body"><ellipse cx="119" cy="79" rx="31" ry="58" fill="url(#rim-${item.id})" stroke="#171b26" stroke-opacity=".15"/><path d="M58 36 H117 C129 39 132 119 117 124 H58Z" fill="${item.hex}"/><g class="wound-strands" fill="none" stroke="#ffffff" stroke-opacity=".38" stroke-width="1.1">${strands}</g><ellipse cx="58" cy="79" rx="32" ry="58" fill="url(#rim-${item.id})" stroke="#171b26" stroke-opacity=".16"/><g class="spool-face"><ellipse cx="58" cy="79" rx="24" ry="47" fill="none" stroke="#a3aab8" stroke-width="1"/><ellipse cx="58" cy="79" rx="10" ry="18" fill="#2b3242"/><path d="M52 39 Q58 33 64 39 L64 53 Q58 48 52 53Z M52 105 Q58 110 64 105 L64 119 Q58 125 52 119Z M36 65 Q39 57 43 60 L43 94 Q39 98 36 89Z M73 60 Q78 57 80 65 L80 89 Q78 98 73 94Z" fill="#b7bdc9"/><ellipse cx="58" cy="79" rx="6" ry="11" fill="#12151d"/></g><path class="filament-tail" d="M126 111 Q151 109 155 126 Q158 145 177 138" fill="none" stroke="${item.hex}" stroke-width="2.5" stroke-linecap="round"/></g></svg>`;
  }
  function controls() {
    for (const id of [
      'addButton',
      'exportButton',
      'importButton',
      'importFile',
      'paletteButton',
      'createPalette',
    ])
      $('#' + id).disabled = !ready || busy || (blocked && id !== 'exportButton');
    $('#saveItem').disabled = busy || blocked;
    $('#deleteButton').disabled = busy || blocked;
    $('#paletteForm button[type=submit]').disabled = busy || blocked;
    $('#saveBrowser').disabled = !ready || busy;
  }
  function editorDirty() {
    return $('#editorDialog').open && formSnapshot() !== formBaseline;
  }
  function tabState() {
    return {
      api,
      ready,
      blocked,
      libraryJson: JSON.stringify(library),
      keptSnapshot,
      browserStale,
      browserCopy,
      browserUnreadable,
      editorDirty: editorDirty(),
      recovery: tabRecovery,
    };
  }
  function render() {
    controls();
    const stats = ready ? L.stats(library) : null;
    for (const [id, key] of [
      ['typeCount', 'items'],
      ['spoolCount', 'quantity'],
      ['possibleCount', 'possibleExtra'],
      ['reviewCount', 'review'],
    ])
      $('#' + id).textContent = stats ? stats[key] : '—';
    $('#reviewFilter').setAttribute('aria-pressed', String(reviewOnly));
    const query = $('#searchInput').value.trim().toLocaleLowerCase(),
      material = $('#materialFilter').value,
      use = $('#useFilter').value;
    const items = ready
      ? library.items.filter(
          (i) =>
            (!query ||
              [i.colour, i.brand, i.variant, i.material, i.code, i.note, i.source, i.hex]
                .join(' ')
                .toLocaleLowerCase()
                .includes(query)) &&
            (!material || i.material === material) &&
            (!use || i.use === use) &&
            (!reviewOnly || L.needsReview(i)),
        )
      : [];
    const filtered = !!(query || material || use || reviewOnly);
    $('#clearFilters').hidden = !filtered;
    $('#resultCount').textContent = ready
      ? `${items.length}${filtered ? ' of ' + library.items.length : ''} ${items.length === 1 ? 'entry' : 'entries'}`
      : 'Library unavailable';
    $('#libraryGrid').innerHTML = items
      .map(
        (i) =>
          `<button class="filament-card" data-edit-id="${i.id}" aria-label="Edit ${esc(label(i))}"><div class="card-swatch" style="background:${i.hex}16;color:var(--ink)">${spool(i)}<span class="card-material">${esc(i.material)}</span><span class="card-qty">×${i.quantity}</span><span class="swatch-hex">${i.hex.toUpperCase()}</span></div><div class="card-info"><h2>${esc(label(i))}</h2><p class="card-meta">${esc(meta(i) || 'Label unrecorded')}</p>${i.note ? `<p class="card-note">${esc(i.note)}</p>` : ''}<div class="card-bottom"><span class="card-extra">${i.possibleExtra ? '+' + i.possibleExtra + ' possible' : i.remainingG !== null ? i.remainingG + ' g remaining' : 'Label details'}</span>${L.needsReview(i) ? '<span class="chip verify">Verify</span>' : i.use === 'support' ? '<span class="chip">Support</span>' : i.use === 'preview' ? '<span class="chip">Preview</span>' : ''}</div></div></button>`,
      )
      .join('');
    $('#emptyState').hidden = !ready || items.length > 0;
    $('#emptyState h2').textContent = filtered ? 'No matching filament' : 'No filament yet';
    $('#emptyState p').textContent = filtered
      ? 'Try another search or clear the filters.'
      : 'Add a spool or import a JSON backup.';
    $('#paletteBar').hidden = !ready || library.palette.length === 0;
    $('#createPalette').hidden = !ready || !library.items.length || library.palette.length > 0;
    $('#paletteSwatches').innerHTML = library.palette
      .map((id) => {
        const item = library.items.find((i) => i.id === id);
        return `<span class="palette-dot" style="background:${item.hex}" role="img" aria-label="${esc(label(item))}" title="${esc(label(item))}"></span>`;
      })
      .join('');
    const status = L.storageStatus(tabState());
    $('#modeLabel').textContent = status.mode;
    $('#saveStatus').textContent = status.text;
  }
  function confirmAction(title, text, accept = 'Continue') {
    return new Promise((resolve) => {
      confirmResolve = resolve;
      $('#confirmTitle').textContent = title;
      $('#confirmText').textContent = text;
      $('#confirmAccept').textContent = accept;
      $('#confirmDialog').showModal();
      $('#confirmCancel').focus();
    });
  }
  function finishConfirm(value) {
    $('#confirmDialog').close();
    const resolve = confirmResolve;
    confirmResolve = null;
    resolve?.(value);
  }
  $('#confirmCancel').onclick = () => finishConfirm(false);
  $('#confirmAccept').onclick = () => finishConfirm(true);
  $('#confirmDialog').addEventListener('cancel', (e) => {
    e.preventDefault();
    finishConfirm(false);
  });
  async function request(endpoint, options = {}) {
    const controller = new AbortController(),
      timer = setTimeout(() => controller.abort(), 15000);
    try {
      return await fetch(endpoint, {
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        ...options,
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }
  }
  async function loadServer() {
    busy = true;
    ready = false;
    message('Loading library…');
    render();
    try {
      const r = await request(api);
      if (!r.ok) throw Error('Server did not return a library');
      const data = L.parseEnvelope(await r.text());
      library = data.library;
      revision = data.revision;
      blocked = false;
      ready = true;
      message('');
    } catch {
      message('Library could not be loaded. No local fallback was used.', true);
    } finally {
      busy = false;
      render();
    }
  }
  async function saveLibrary(next) {
    try {
      next = L.validate(next);
    } catch (e) {
      showFormError(e.message);
      return false;
    }
    if (!ready || busy || blocked) return false;
    busy = true;
    controls();
    try {
      if (api) {
        const r = await request(api, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ revision, library: next }),
        });
        if (r.status === 409) {
          blocked = true;
          message('Library changed elsewhere. Reload before saving; your edit is still open.', true);
          showFormError('Library changed elsewhere. Reload before saving.');
          return false;
        }
        if (!r.ok) {
          if (r.status === 400) {
            showFormError('Server rejected the library. Check the values.');
            return false;
          }
          throw Error('Save failed');
        }
        const result = L.parseEnvelope(await r.text());
        if (JSON.stringify(result.library) !== JSON.stringify(next))
          throw Error('Unexpected saved library');
        library = result.library;
        revision = result.revision;
      } else library = next;
      message('');
      render();
      return true;
    } catch {
      if (api) blocked = true;
      message('Save unconfirmed. Your edit is still open; reload before retrying.', !!api);
      showFormError('Save unconfirmed. Reload before retrying.');
      return false;
    } finally {
      busy = false;
      render();
    }
  }
  function showFormError(text) {
    if ($('#editorDialog').open) {
      $('#formError').textContent = text;
      $('#formError').hidden = false;
      if (blocked) {
        const button = document.createElement('button');
        button.id = 'formReload';
        button.type = 'button';
        button.textContent = 'Reload latest';
        button.onclick = reloadLatest;
        $('#formError').append(document.createElement('br'), button);
      }
    } else message(text);
  }
  function readDraft() {
    const item = { id: editingId };
    for (const k of FIELDS) {
      const value = $('#editorForm').elements.namedItem(k).value;
      item[k] = ['quantity', 'possibleExtra'].includes(k)
        ? Number(value)
        : ['nominalG', 'remainingG'].includes(k)
          ? value.trim() === ''
            ? null
            : Number(value)
          : value.trim();
    }
    return item;
  }
  function formSnapshot() {
    return JSON.stringify([...new FormData($('#editorForm')).entries()]);
  }
  function openEditor(id = null) {
    if (!ready || busy || blocked) return;
    isNew = !id;
    const item = id ? library.items.find((i) => i.id === id) : L.createItem(library);
    if (!item) return;
    editingId = item.id;
    for (const k of FIELDS)
      $('#editorForm').elements.namedItem(k).value = item[k] === null ? '' : item[k];
    $('#colourPicker').value = item.hex;
    $('#editorTitle').textContent = isNew ? 'Add filament' : label(item);
    $('#deleteButton').hidden = isNew;
    $('#formError').hidden = true;
    $('#editorDialog .label-details').open = false;
    formBaseline = formSnapshot();
    $('#editorDialog').showModal();
    $('#colourName').focus();
  }
  async function closeEditor() {
    if (busy) return;
    if (
      formSnapshot() !== formBaseline &&
      !(await confirmAction('Discard this edit?', 'Your unsaved changes will be discarded.', 'Discard'))
    )
      return;
    $('#editorDialog').close();
  }
  $('#addButton').onclick = () => openEditor();
  $('#libraryGrid').onclick = (e) => {
    const card = e.target.closest('[data-edit-id]');
    if (card) {
      card.classList.remove('winding');
      void card.offsetWidth;
      card.classList.add('winding');
      openEditor(card.dataset.editId);
    }
  };
  $('#closeEditor').onclick = closeEditor;
  $('#cancelEditor').onclick = closeEditor;
  $('#editorDialog').addEventListener('cancel', (e) => {
    e.preventDefault();
    closeEditor();
  });
  $('#colourPicker').oninput = (e) => ($('#hexInput').value = e.target.value);
  $('#hexInput').oninput = (e) => {
    if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) $('#colourPicker').value = e.target.value;
  };
  $('#editorForm').onsubmit = async (e) => {
    e.preventDefault();
    $('#formError').hidden = true;
    try {
      if ([...$('#editorForm').elements].some((el) => el.validity?.badInput))
        throw Error('Enter a valid number');
      const next = L.upsert(library, readDraft());
      if (await saveLibrary(next)) {
        $('#editorDialog').close();
        toast(isNew ? 'Filament added' : 'Filament updated');
      }
    } catch (error) {
      showFormError(error.message);
    }
  };
  $('#deleteButton').onclick = async () => {
    const inPalette = library.palette.includes(editingId);
    if (
      !(await confirmAction(
        'Delete this filament?',
        inPalette
          ? 'This also clears the four-colour palette. Other filament stays unchanged.'
          : 'This removes the entry and its quantity from the library.',
        'Delete',
      ))
    )
      return;
    try {
      if (await saveLibrary(L.remove(library, editingId, { clearPalette: inPalette }))) {
        $('#editorDialog').close();
        toast('Filament deleted');
      }
    } catch (e) {
      showFormError(e.message);
    }
  };
  for (const id of ['searchInput', 'materialFilter', 'useFilter'])
    $('#' + id).addEventListener(id === 'searchInput' ? 'input' : 'change', render);
  $('#reviewFilter').onclick = () => {
    reviewOnly = !reviewOnly;
    render();
  };
  $('#clearFilters').onclick = () => {
    $('#searchInput').value = '';
    $('#materialFilter').value = '';
    $('#useFilter').value = '';
    reviewOnly = false;
    render();
  };
  $('#exportButton').onclick = () => {
    if (!ready) return;
    const blob = new Blob([JSON.stringify(library)], { type: 'application/json' }),
      url = URL.createObjectURL(blob),
      a = document.createElement('a');
    a.href = url;
    a.download = 'filament-library.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('Download requested. Check your downloads.');
  };
  $('#importButton').onclick = () => $('#importFile').click();
  $('#importFile').onchange = async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file || !ready || busy || blocked) return;
    try {
      if (file.size > L.MAX_BYTES) throw Error('JSON exceeds the 1 MB limit');
      const next = L.parse(await file.text()),
        stats = L.stats(next);
      if (
        !(await confirmAction(
          'Replace this library?',
          `${stats.items} entries and ${stats.quantity} confirmed units will replace the current ${library.items.length} entries. Keep a backup first.`,
          'Replace library',
        ))
      )
        return;
      if (await saveLibrary(next)) toast('Library imported');
    } catch (error) {
      message('Import rejected. ' + error.message);
    }
  };
  async function reloadLatest() {
    if (busy) return;
    if ($('#editorDialog').open) {
      if (
        !(await confirmAction(
          'Reload and discard this edit?',
          'The latest library will replace the view. Your unsaved edit will be discarded.',
          'Reload',
        ))
      )
        return;
      $('#editorDialog').close();
    }
    await loadServer();
  }
  $('#reloadButton').onclick = reloadLatest;
  function openStorage() {
    $('#storageDescription').textContent = api
      ? 'Changes are saved to the connected server. Browser storage is not used.'
      : browserUnreadable
        ? 'The browser copy on this device cannot be read. Import a backup, save a new copy, or clear it.'
        : browserCopy
          ? 'A browser copy exists on this device. Nothing auto-saves: save again after edits, or clear it.'
          : 'Edits stay in this tab until you save a browser copy or a JSON backup. Save a browser copy only on a device you trust.';
    $('#browserStorageActions').hidden = !!api;
    $('#clearBrowser').disabled = !browserCopy && !browserUnreadable;
    if (!api && browserObserved === undefined)
      storageButton('reloadBrowser', 'Reload browser copy', reloadBrowserCopy).hidden = false;
    $('#storageDialog').showModal();
  }
  $('#storageButton').onclick = openStorage;
  $('#closeStorage').onclick = () => $('#storageDialog').close();
  function storageButton(id, text, handler) {
    let button = $('#' + id);
    if (!button) {
      button = document.createElement('button');
      button.id = id;
      button.textContent = text;
      button.onclick = handler;
      $('#browserStorageActions').append(button);
    }
    return button;
  }
  function storageChanged() {
    const latest = localStorage.getItem(STORAGE_KEY);
    if (latest === browserObserved) return false;
    browserStale = true;
    render();
    $('#storageDescription').textContent =
      'Browser copy changed in another tab. This tab is unchanged. Reload the saved copy before saving or clearing.';
    storageButton('reloadBrowser', 'Reload browser copy', reloadBrowserCopy).hidden = false;
    return true;
  }
  async function reloadBrowserCopy() {
    let raw, next;
    try {
      raw = localStorage.getItem(STORAGE_KEY);
      next = raw === null ? L.empty() : L.parse(raw);
    } catch {
      $('#storageDescription').textContent = 'The browser copy cannot be read. This tab is unchanged.';
      return;
    }
    if (
      !(await confirmAction(
        'Reload browser copy?',
        "The saved copy will replace the view. This tab's current library and any open edit will be kept in Restore previous tab.",
        'Reload copy',
      ))
    )
      return;
    try {
      raw = localStorage.getItem(STORAGE_KEY);
      next = raw === null ? L.empty() : L.parse(raw);
    } catch {
      $('#storageDescription').textContent =
        'The browser copy changed and cannot be read. This tab is unchanged.';
      return;
    }
    tabRecovery = {
      library: L.validate(library),
      editor: $('#editorDialog').open
        ? {
            id: editingId,
            isNew,
            entries: [...new FormData($('#editorForm')).entries()],
            baseline: formBaseline,
          }
        : null,
    };
    tabRecovery.unsaved = L.recoveryHoldsEdits(tabRecovery, JSON.stringify(next));
    if ($('#editorDialog').open) $('#editorDialog').close();
    library = next;
    browserStale = false;
    browserUnreadable = false;
    browserObserved = raw;
    browserCopy = raw === null ? null : JSON.stringify(next);
    keptSnapshot = JSON.stringify(next);
    render();
    $('#clearBrowser').disabled = raw === null;
    $('#reloadBrowser').hidden = true;
    storageButton('restoreTab', 'Restore previous tab', restorePreviousTab).hidden = false;
    storageButton('discardTab', 'Discard previous tab', discardPreviousTab).hidden = false;
    $('#storageDescription').textContent =
      'Browser copy loaded. Your previous tab library is still available in Restore previous tab.';
  }
  function hideRecoveryButtons() {
    $('#restoreTab').hidden = true;
    $('#discardTab').hidden = true;
  }
  async function discardPreviousTab() {
    if (!tabRecovery) return;
    if (
      tabRecovery.unsaved &&
      !(await confirmAction(
        'Discard previous tab?',
        'The previous tab library and its unsaved edits will be lost.',
        'Discard',
      ))
    )
      return;
    tabRecovery = null;
    hideRecoveryButtons();
    render();
    $('#storageDescription').textContent = 'Previous tab discarded. The browser copy was not changed.';
  }
  async function restorePreviousTab() {
    if (!tabRecovery) return;
    if (
      L.restoreNeedsConfirm(tabState()) &&
      !(await confirmAction(
        'Restore previous tab?',
        'Edits made since the reload will be discarded.',
        'Restore',
      ))
    )
      return;
    if (!tabRecovery) return;
    const recovery = tabRecovery;
    tabRecovery = null;
    library = recovery.library;
    render();
    hideRecoveryButtons();
    $('#storageDescription').textContent =
      'Previous tab restored in memory. The browser copy was not changed.';
    if (recovery.editor) {
      $('#storageDialog').close();
      openEditor(recovery.editor.isNew ? null : recovery.editor.id);
      editingId = recovery.editor.id;
      isNew = recovery.editor.isNew;
      for (const [key, value] of recovery.editor.entries)
        if (FIELDS.includes(key)) $('#editorForm').elements.namedItem(key).value = value;
      formBaseline = recovery.editor.baseline;
      $('#colourPicker').value = $('#hexInput').value;
    }
  }
  $('#saveBrowser').onclick = async () => {
    if (!ready || api) return;
    try {
      if (storageChanged()) return;
      const data = JSON.stringify(L.validate(library));
      if (
        L.saveNeedsReplaceConfirm({ browserCopy, browserUnreadable, data }) &&
        !(await confirmAction(
          'Replace browser copy?',
          'The saved copy on this device will be replaced.',
          'Save copy',
        ))
      )
        return;
      if (storageChanged()) return;
      localStorage.setItem(STORAGE_KEY, data);
      browserObserved = data;
      browserStale = false;
      browserUnreadable = false;
      browserCopy = data;
      keptSnapshot = data;
      render();
      $('#storageDescription').textContent =
        'Saved on this device. Future edits stay in this tab until you save again.';
      $('#clearBrowser').disabled = false;
      toast('Browser copy saved');
    } catch {
      $('#storageDescription').textContent = 'Browser storage failed. Request a JSON backup instead.';
    }
  };
  $('#clearBrowser').onclick = async () => {
    if (api) return;
    try {
      if (storageChanged()) return;
      if (
        !(await confirmAction(
          'Clear the browser copy?',
          'This tab stays open. Request a backup before closing it.',
          'Clear copy',
        ))
      )
        return;
      if (storageChanged()) return;
      localStorage.removeItem(STORAGE_KEY);
      browserObserved = null;
      browserStale = false;
      browserUnreadable = false;
      browserCopy = null;
      keptSnapshot = JSON.stringify(L.empty());
      render();
      $('#storageDescription').textContent = 'Browser copy removed. This tab is unchanged.';
      $('#clearBrowser').disabled = true;
    } catch {
      $('#storageDescription').textContent = 'Browser copy could not be cleared.';
    }
  };
  function openPalette() {
    if (!ready || !library.items.length || busy || blocked) return;
    $('#paletteFields').innerHTML = [0, 1, 2, 3]
      .map((n) => {
        const id = library.palette[n] || library.items[n % library.items.length].id,
          item = library.items.find((i) => i.id === id);
        return `<label class="palette-option"><span class="palette-dot" style="background:${item.hex}" aria-hidden="true"></span><select name="palette${n}" aria-label="Palette colour ${n + 1}">${library.items.map((i) => `<option value="${i.id}" ${id === i.id ? 'selected' : ''}>${esc(label(i))} · ${esc(i.variant || i.material)} · ${esc(i.material)} · ${i.id}</option>`).join('')}</select></label>`;
      })
      .join('');
    $('#paletteDialog').showModal();
  }
  $('#paletteButton').onclick = openPalette;
  $('#createPalette').onclick = openPalette;
  $('#closePalette').onclick = () => $('#paletteDialog').close();
  $('#paletteFields').onchange = (e) => {
    const item = library.items.find((i) => i.id === e.target.value);
    if (item) e.target.closest('label').querySelector('.palette-dot').style.background = item.hex;
  };
  $('#paletteForm').onsubmit = async (e) => {
    e.preventDefault();
    const ids = [...$('#paletteFields').querySelectorAll('select')].map((s) => s.value);
    if (await saveLibrary(L.setPalette(library, ids))) {
      $('#paletteDialog').close();
      toast('Palette saved');
    }
  };
  $('#clearPalette').onclick = async () => {
    if (!library.palette.length) {
      $('#paletteDialog').close();
      return;
    }
    if (
      (await confirmAction(
        'Clear the palette?',
        'Filament entries and quantities stay unchanged.',
        'Clear palette',
      )) &&
      (await saveLibrary(L.setPalette(library, [])))
    )
      $('#paletteDialog').close();
  };
  window.addEventListener('storage', (e) => {
    if (!api && e.key === STORAGE_KEY && e.newValue !== browserObserved) {
      browserStale = true;
      message(
        'Browser copy changed in another tab. This tab is unchanged. Open Storage to reload safely.',
      );
      render();
    }
  });
  window.addEventListener('beforeunload', (e) => {
    if (L.needsUnloadGuard(tabState())) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
  async function start() {
    for (const material of L.MATERIALS) {
      $('#materialFilter').insertAdjacentHTML('beforeend', `<option>${material}</option>`);
      $('#materialInput').insertAdjacentHTML('beforeend', `<option>${material}</option>`);
    }
    const marker = document.documentElement.getAttribute('data-library-api');
    if (marker !== null) {
      if (marker !== '/api/library' || new URL(marker, location.href).origin !== location.origin) {
        message('Invalid server configuration. No connection was made.');
        render();
        return;
      }
      api = marker;
      await loadServer();
      return;
    }
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      browserObserved = saved;
      if (saved !== null) {
        library = L.parse(saved);
        browserCopy = JSON.stringify(library);
        keptSnapshot = browserCopy;
      }
    } catch {
      message('Browser copy could not be read. Import a backup or clear the saved copy.');
      library = L.empty();
      browserCopy = null;
      keptSnapshot = JSON.stringify(library);
      browserUnreadable = true;
    }
    ready = true;
    render();
  }
  start();
})();
