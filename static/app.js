'use strict';
const $ = selector => document.querySelector(selector);
const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; };
const clone = value => structuredClone(value);
const lower = value => String(value || '').toLowerCase();
const collator = new Intl.Collator('en', {numeric: true, sensitivity: 'base'});
let sortField = 'code', sortDirection = 'asc';
try {
  const saved = JSON.parse(localStorage.getItem('hierarchy-studio-sort') || 'null');
  if (saved && ['code','name','id'].includes(saved.field)) sortField = saved.field;
  if (saved && ['asc','desc'].includes(saved.direction)) sortDirection = saved.direction;
} catch (_) { /* Sorting also works when browser storage is unavailable. */ }
function compareNodes(a, b) {
  const left = a[sortField] || '', right = b[sortField] || '';
  // Missing codes stay last in either direction; equal values use name, then ID.
  if (!left && right) return 1;
  if (left && !right) return -1;
  const result = collator.compare(left, right) || collator.compare(a.name, b.name) ||
    collator.compare(a.id, b.id) || a.id.localeCompare(b.id);
  return sortDirection === 'desc' ? -result : result;
}
let nodes = [], baseline = [], revision = 0, selected = null, query = '', busy = true, loaded = false, loadError = '';
let expanded = new Set(), toastTimer, dragId = null;
let nodeIndex = new Map(), childIndex = new Map(), depthIndex = new Map();
function rebuild() {
  nodeIndex = new Map(nodes.map(n => [n.id, n])); childIndex = new Map(); depthIndex = new Map();
  for (const n of nodes) { if (!childIndex.has(n.parent_id)) childIndex.set(n.parent_id, []); childIndex.get(n.parent_id).push(n); }
  for (const group of childIndex.values()) group.sort(compareNodes);
  const stack = children(null).map(n => [n, 0]);
  while (stack.length) { const [n, depth] = stack.pop(); if (depthIndex.has(n.id)) continue; depthIndex.set(n.id, depth); for (const child of children(n.id)) stack.push([child, depth + 1]); }
}
const byId = id => nodeIndex.get(id);
const children = id => childIndex.get(id) || [];
const labelFor = n => `${n.name} · ${n.code || n.id}`;
const roleFor = n => !n.parent_id ? ['Root', 'market', '◈'] : children(n.id).length ? ['Parent', 'region', '▦'] : ['Leaf', 'branch', '⌂'];
const changes = () => {
  const before = new Map(baseline.map(n => [n.id, n]));
  const after = new Map(nodes.map(n => [n.id, n]));
  return [...new Set([...before.keys(), ...after.keys()])].filter(id => {
    const a = before.get(id), b = after.get(id);
    return !a || !b || [...new Set([...Object.keys(a), ...Object.keys(b)])].some(k => a[k] !== b[k]);
  });
};
async function api(path, options = {}) {
  const headers = {'Content-Type': 'application/json', 'X-CSRF-Token': $('meta[name="csrf-token"]').content};
  const response = await fetch(path, {headers, ...options});
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try { message = (await response.json()).error || message; } catch (_) {}
    throw new Error(message);
  }
  return response;
}
function toast(message, error = false) {
  clearTimeout(toastTimer);
  const el = $('#toast'); el.textContent = message; el.classList.toggle('error', error); el.hidden = false;
  toastTimer = setTimeout(() => el.hidden = true, error ? 12000 : 4500);
}
async function confirmAction(title, message, action) {
  $('#confirm-title').textContent = title; $('#confirm-message').textContent = message;
  $('#confirm-ok').textContent = action;
  const dialog = $('#confirm-dialog'); dialog.showModal();
  return new Promise(resolve => {
    $('#confirm-ok').onclick = () => { dialog.close(); resolve(true); };
    $('#confirm-cancel').onclick = () => { dialog.close(); resolve(false); };
    dialog.oncancel = () => resolve(false);
  });
}
function pathFor(id) {
  const path = [], seen = new Set(); let n = byId(id);
  while (n && !seen.has(n.id)) { seen.add(n.id); path.push(n); n = byId(n.parent_id); }
  return path.reverse();
}
function reveal(id) { for (const n of pathFor(id)) expanded.add(n.id); }
function descendantIds(id) {
  const result = new Set(), stack = children(id).map(n => n.id);
  while (stack.length) { const current = stack.pop(); if (result.has(current)) continue; result.add(current); for (const n of children(current)) stack.push(n.id); }
  return result;
}
function allowedParent(nodeId, parentId) {
  if (parentId === null) return true;
  if (!byId(parentId)) return false;
  const seen = new Set(); let current = byId(parentId);
  while (current && !seen.has(current.id)) { if (current.id === nodeId) return false; seen.add(current.id); current = byId(current.parent_id); }
  return true;
}
function clearSearch() { query = ''; $('#search').value = ''; }
function moveNode(nodeId, parentId) {
  if (busy || !loaded) return;
  const n = byId(nodeId);
  if (!n) return;
  if (!allowedParent(nodeId, parentId)) { toast('That move would create a cycle. Choose a parent outside this node’s subtree.', true); return; }
  if (n.parent_id === parentId) return;
  n.parent_id = parentId; selected = nodeId; clearSearch(); rebuild(); reveal(nodeId); render();
  toast(`Moved ${n.name} ${parentId ? 'under ' + byId(parentId).name : 'to the root level'}. Save to keep this change.`);
}
function render() {
  rebuild();
  $('#total-count').textContent = loaded ? nodes.length : '—';
  $('#connection-count').textContent = loaded ? nodes.filter(n => n.parent_id !== null).length : '—';
  $('#root-count').textContent = loaded ? children(null).length : '—';
  $('#revision').textContent = `Revision ${revision || '—'}`;
  let levels = 0; for (const depth of depthIndex.values()) levels = Math.max(levels, depth + 1);
  $('#level-count').textContent = `${levels} level${levels === 1 ? '' : 's'}`;
  const count = changes().length;
  $('.draft-bar').classList.toggle('dirty', count > 0);
  $('#draft-status').textContent = !loaded ? (loadError ? 'Hierarchy unavailable' : 'Loading hierarchy…') : count ? `${count} node${count === 1 ? '' : 's'} changed` : 'All changes saved';
  $('#draft-summary').textContent = !loaded ? (loadError || 'Connecting to the database') : count ? 'Review your draft, then save when ready' : 'Your hierarchy is up to date';
  $('#save-btn').textContent = busy && loaded ? 'Please wait…' : 'Save changes';
  $('#save-btn').disabled = !loaded || !count || busy; $('#discard-btn').disabled = !loaded || !count || busy;
  for (const id of ['new-btn','add-btn','import-btn','export-btn']) $(`#${id}`).disabled = !loaded || busy;
  renderTree(); renderDetails();
}
function renderTree() {
  const tree = $('#tree'); tree.replaceChildren();
  if (!loaded) { tree.append(make('div', 'empty', loadError || 'Loading hierarchy…')); return; }
  const shown = new Set();
  if (query) for (const n of nodes) {
    if (![n.name, n.code, n.id, n.city, n.state, n.country].some(v => lower(v).includes(query))) continue;
    let current = n;
    while (current && !shown.has(current.id)) { shown.add(current.id); current = byId(current.parent_id); }
  }
  const fragment = document.createDocumentFragment();
  const stack = [...children(null)].reverse(); let visibleCount = 0;
  while (stack.length) {
    const n = stack.pop();
    if (query && !shown.has(n.id)) continue;
    visibleCount++;
    const depth = depthIndex.get(n.id) || 0;
    const [role, palette, icon] = roleFor(n);
    const row = make('div', `tree-row indent-${Math.min(depth, 6)}` + (selected === n.id ? ' selected' : ''));
    row.dataset.id = n.id; row.dataset.depth = depth; row.draggable = !busy;
    const nested = children(n.id);
    if (nested.length) {
      const isOpen = Boolean(query) || expanded.has(n.id);
      const toggle = make('button', 'toggle', isOpen ? '▾' : '▸');
      toggle.setAttribute('aria-label', `Toggle ${n.name}`); toggle.setAttribute('aria-expanded', String(isOpen));
      toggle.onclick = () => { expanded.has(n.id) ? expanded.delete(n.id) : expanded.add(n.id); renderTree(); };
      row.append(toggle);
    } else row.append(make('span', 'toggle-spacer'));
    row.append(make('span', `node-icon ${palette}`, icon));
    const button = make('button', 'node-select', n.name);
    button.append(make('small', '', `${n.code || 'No code'} · ID: ${n.id}`));
    button.setAttribute('aria-label', `Select ${n.name}`); button.setAttribute('aria-pressed', String(selected === n.id));
    button.title = `${n.name}\nCode: ${n.code || '—'}\nID: ${n.id}\nLevel ${depth + 1}`;
    button.onclick = () => { selected = n.id; render(); };
    row.append(button, make('span', 'node-kind', depth > 5 ? `Level ${depth + 1}` : role));
    if (nested.length) row.append(make('span', 'node-total', nested.length));
    row.ondragstart = e => { if (busy) {e.preventDefault(); return;} dragId = n.id; e.dataTransfer.setData('text/plain', n.id); e.dataTransfer.effectAllowed = 'move'; };
    row.ondragend = () => { dragId = null; for (const el of document.querySelectorAll('.drop-target')) el.classList.remove('drop-target'); };
    row.ondragover = e => { if (!busy && dragId && dragId !== n.id && allowedParent(dragId, n.id)) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; row.classList.add('drop-target'); } };
    row.ondragleave = () => row.classList.remove('drop-target');
    row.ondrop = e => { e.preventDefault(); row.classList.remove('drop-target'); moveNode(e.dataTransfer.getData('text/plain'), n.id); dragId = null; };
    fragment.append(row);
    if (query || expanded.has(n.id)) for (let i = nested.length - 1; i >= 0; i--) stack.push(nested[i]);
  }
  tree.append(fragment);
  if (!visibleCount) tree.append(make('div', 'empty', query ? 'No matching nodes. Try a name, code, or ID.' : 'No nodes yet. Add a root node or import a file.'));
  $('#node-count').textContent = `${visibleCount} shown · ${nodes.length} total nodes`;
}
function field(labelText, name, value, options = null) {
  const label = make('label', '', labelText);
  const input = make(options ? 'select' : 'input'); input.name = name;
  if (options) for (const option of options) { const el = make('option', '', option.name); el.value = option.id; input.append(el); }
  input.value = value || ''; input.maxLength = 200; input.disabled = busy;
  label.append(input); return label;
}
function parentOptions(nodeId = null) {
  const excluded = nodeId ? descendantIds(nodeId) : new Set(); excluded.add(nodeId);
  return [{id:'', name:'No parent (root level)'}, ...nodes.filter(n => !excluded.has(n.id))
    .sort(compareNodes).map(n => ({id:n.id, name:labelFor(n)}))];
}
function renderDetails() {
  const panel = $('#details'); panel.replaceChildren();
  const n = byId(selected);
  if (!n) { panel.append(make('div', 'empty', 'Select a node to view its ID, code, name, and parent.')); return; }
  const [role, palette, icon] = roleFor(n);
  const top = make('div', 'detail-top');
  top.append(make('span', `node-icon ${palette}`, icon), make('div', 'type-label', `${role} · Level ${(depthIndex.get(n.id) || 0) + 1}`), make('h2', '', n.name), make('span', 'id-label', `ID: ${n.id}`));
  panel.append(top);
  const form = make('form', 'detail-content'); form.id = 'detail-form';
  form.append(field('Code', 'code', n.code));
  const name = field('Name', 'name', n.name); name.querySelector('input').required = true; form.append(name);
  form.append(field('Parent', 'parent_id', n.parent_id, parentOptions(n.id)));
  form.append(make('div', 'section-label', 'HIERARCHY PATH'), make('div', 'path', pathFor(n.id).map(p => p.name).join(' › ')));
  const direct = children(n.id), count = make('div', 'detail-counts');
  for (const [label, value] of [['Children', direct.length], ['Descendants', descendantIds(n.id).size]]) { const span = make('span', '', label); span.prepend(make('b', '', value)); count.append(span); }
  form.append(count);
  const add = make('button', '', '＋ Add child'); add.type = 'button'; add.disabled = busy;
  add.onclick = () => openAdd(n.id); form.append(add);
  const actions = make('div', 'detail-actions');
  const remove = make('button', 'danger', 'Delete node'); remove.type = 'button'; remove.disabled = direct.length > 0 || busy;
  remove.title = direct.length ? 'Move or delete child nodes first' : 'Remove this node from your draft';
  remove.onclick = async () => {
    if (busy || !await confirmAction('Delete node?', `Remove ${n.name} from your draft? This takes effect when you save.`, 'Delete node')) return;
    nodes = nodes.filter(item => item.id !== n.id); selected = n.parent_id; render(); toast('Node removed from draft.');
  };
  const update = make('button', 'primary', 'Update draft'); update.type = 'submit'; update.disabled = busy;
  actions.append(remove, update); form.append(actions, make('p', 'detail-note', 'Update draft applies these fields. Save changes commits all draft edits. Moving a parent also moves its descendants.'));
  form.onsubmit = e => {
    e.preventDefault(); if (busy) return;
    const data = Object.fromEntries(new FormData(form)), parent = data.parent_id || null;
    if (!data.name.trim()) { toast('Please enter a name.', true); return; }
    if (!allowedParent(n.id, parent)) { toast('That parent would create a cycle.', true); return; }
    n.code = data.code.trim(); n.name = data.name.trim(); n.parent_id = parent;
    rebuild(); reveal(n.id); render(); toast('Node updated in your draft.');
  };
  panel.append(form);
}
function openAdd(parentId = null) {
  if (busy || !loaded) return;
  $('#node-form').reset(); const select = $('#new-parent'); select.replaceChildren();
  for (const option of parentOptions()) { const el = make('option', '', option.name); el.value = option.id; select.append(el); }
  select.value = parentId || ''; $('#node-dialog').showModal();
}
async function download(format) {
  try {
    const response = await api('/api/export', {method: 'POST', body: JSON.stringify({nodes, format})});
    const blob = await response.blob(), url = URL.createObjectURL(blob);
    const link = make('a'); link.href = url; link.download = `Parent_Child_Hierarchy.${format}`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000); $('#export-dialog').close();
  } catch (e) { toast(e.message, true); }
}
async function historyView() {
  try {
    const {events} = await (await api('/api/history')).json();
    const list = $('#history-list'); list.replaceChildren();
    if (!events.length) list.append(make('p', 'empty', 'No saved changes yet.'));
    for (const event of events) {
      const card = make('article', 'history-event');
      card.append(make('b', '', `Revision ${event.revision} · ${event.changes.length} node changes`), make('small', '', `${new Date(event.timestamp).toLocaleString()} · ${event.actor}`));
      const ul = make('ul');
      for (const change of event.changes) {
        const n = change.after || change.before;
        const li = make('li', '', `${change.action[0].toUpperCase() + change.action.slice(1)} ${n.name} (${n.id})`);
        if (change.before && change.after) {
          const fields = Object.keys(change.after).filter(k => change.after[k] !== change.before[k]);
          for (const key of fields) li.append(make('div', 'change-fields', `${key}: ${change.before[key] || '—'} → ${change.after[key] || '—'}`));
        }
        ul.append(li);
      }
      card.append(ul); list.append(card);
    }
    $('#editor-layout').hidden = true; $('#history-panel').hidden = false;
    $('#nav-history').classList.add('active'); $('#nav-tree').classList.remove('active');
  } catch (e) { toast(e.message, true); }
}
function treeView() { $('#editor-layout').hidden = false; $('#history-panel').hidden = true; $('#nav-tree').classList.add('active'); $('#nav-history').classList.remove('active'); }
function showNewRootFields() {
  const root = $('#new-hierarchy-mode').value === 'root';
  $('#new-root-fields').hidden = !root;
  for (const input of $('#new-root-fields').querySelectorAll('input')) input.disabled = !root;
}
$('#new-hierarchy-mode').onchange = showNewRootFields;
$('#new-btn').onclick = () => {
  if (busy || !loaded) return;
  $('#new-hierarchy-form').reset(); showNewRootFields(); $('#new-hierarchy-dialog').showModal();
};
$('#new-hierarchy-form').onsubmit = async e => {
  e.preventDefault(); if (busy || !loaded) return;
  const data = Object.fromEntries(new FormData(e.target));
  let root = null;
  if (data.mode === 'root') {
    root = {id:data.id.trim(), code:data.code.trim(), name:data.name.trim(), parent_id:null, reltio_id:''};
    if (!root.id || !root.name) { toast('Enter an ID and name for the root node.', true); return; }
    if (/[\x00-\x1f\x7f]/.test(root.id + root.code + root.name)) { toast('IDs, codes, and names cannot contain control characters.', true); return; }
  } else if (data.mode !== 'empty') return;
  if ((nodes.length || changes().length) && !await confirmAction('Replace the current draft?',
      'This replaces your current draft, including unsaved edits. Your saved hierarchy stays unchanged until Save changes. Discard draft can return you to your last save.', 'Create new draft')) return;
  nodes = root ? [root] : []; selected = root?.id || null;
  expanded = new Set(root ? [root.id] : []); dragId = null; clearSearch();
  $('#new-hierarchy-dialog').close(); treeView(); render();
  toast(root ? 'New hierarchy draft created. Use Add child to build it, then save when ready.' : 'Empty hierarchy draft created. Use Add node to create your first root.');
};
$('#add-btn').onclick = () => openAdd();
for (const button of document.querySelectorAll('.close-dialog')) button.onclick = () => button.closest('dialog').close();
$('#node-form').onsubmit = e => {
  e.preventDefault(); if (busy) return;
  const data = Object.fromEntries(new FormData(e.target));
  for (const key of Object.keys(data)) data[key] = data[key].trim();
  if (!data.id || !data.name) { toast('Please enter an ID and name.', true); return; }
  if (/[\x00-\x1f\x7f]/.test(data.id + data.name + data.code)) { toast('IDs, codes, and names cannot contain control characters.', true); return; }
  if (byId(data.id)) { toast('That ID already exists. Enter a unique ID.', true); return; }
  if (nodes.length >= 10000) { toast('This app supports at most 10,000 nodes.', true); return; }
  nodes.push({...data, parent_id: data.parent_id || null, reltio_id:''});
  selected = data.id; clearSearch(); rebuild(); reveal(selected); $('#node-dialog').close(); treeView(); render(); toast('Node added to draft.');
};
$('#search').oninput = e => { query = lower(e.target.value.trim()); renderTree(); };
$('#sort-field').value = sortField;
$('#sort-direction').value = sortDirection;
function changeSort() {
  sortField = $('#sort-field').value; sortDirection = $('#sort-direction').value;
  try { localStorage.setItem('hierarchy-studio-sort', JSON.stringify({field:sortField, direction:sortDirection})); } catch (_) {}
  // Keep field edits, selection, expansion, and the current search intact.
  rebuild(); renderTree();
}
$('#sort-field').onchange = changeSort;
$('#sort-direction').onchange = changeSort;
$('#expand-btn').onclick = () => { expanded = new Set(nodes.map(n => n.id)); renderTree(); };
$('#collapse-btn').onclick = () => { expanded.clear(); renderTree(); };
$('#root-drop').ondragover = e => { if (!busy && dragId && byId(dragId)?.parent_id !== null) { e.preventDefault(); $('#root-drop').classList.add('drop-target'); } };
$('#root-drop').ondragleave = () => $('#root-drop').classList.remove('drop-target');
$('#root-drop').ondrop = e => { e.preventDefault(); $('#root-drop').classList.remove('drop-target'); moveNode(e.dataTransfer.getData('text/plain'), null); dragId = null; };
$('#export-btn').onclick = () => $('#export-dialog').showModal();
$('#download-csv').onclick = () => download('csv'); $('#download-json').onclick = () => download('json');
$('#import-btn').onclick = () => { if (!busy) { $('#import-form').reset(); $('#import-dialog').showModal(); } };
$('#import-form').onsubmit = async e => {
  e.preventDefault(); const file = $('#file-input').files[0]; if (!file || busy) return;
  if (file.size > 4 * 1024 * 1024) { toast('Choose a CSV or TSV smaller than 4 MB.', true); return; }
  busy = true; $('#preview-import-btn').disabled = true; render();
  try {
    const mode = $('#import-mode').value;
    const body = {csv: await file.text(), nodes, mode};
    const result = await (await api('/api/import', {method:'POST', body:JSON.stringify(body)})).json();
    nodes = result.nodes; rebuild();
    selected = byId(selected)?.id || children(null)[0]?.id || null;
    expanded = new Set(children(null).map(n => n.id)); reveal(selected); clearSearch(); treeView(); $('#import-dialog').close();
    toast(`${nodes.length} nodes loaded into your draft (${mode}). Review, then save changes.`);
  } catch (error) { toast(error.message, true); }
  finally { busy = false; $('#preview-import-btn').disabled = false; render(); }
};
$('#save-btn').onclick = async () => {
  if (busy || !loaded) return; busy = true; render();
  try {
    const state = await (await api('/api/state', {method:'PUT', body:JSON.stringify({nodes, revision})})).json();
    nodes = state.nodes; baseline = clone(nodes); revision = state.revision; toast(`Changes saved · revision ${revision}`);
    if (!$('#history-panel').hidden) await historyView();
  } catch (e) { toast(e.message, true); }
  finally { busy = false; render(); }
};
$('#discard-btn').onclick = async () => {
  if (busy || !await confirmAction('Discard this draft?', 'All changes since your last save will be discarded.', 'Discard draft')) return;
  nodes = clone(baseline); rebuild(); selected = byId(selected)?.id || children(null)[0]?.id || null; reveal(selected); render(); toast('Draft discarded.');
};
$('#nav-history').onclick = historyView; $('#nav-tree').onclick = treeView; $('#back-btn').onclick = treeView;
document.addEventListener('keydown', e => { if (e.key === '/' && !['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName) && !document.querySelector('dialog[open]')) { e.preventDefault(); $('#search').focus(); } });
window.addEventListener('beforeunload', e => { if (changes().length) { e.preventDefault(); e.returnValue = ''; } });
(async () => {
  try {
    const state = await (await api('/api/state')).json(); nodes = state.nodes; baseline = clone(nodes); revision = state.revision; loaded = true; rebuild();
    selected = children(null)[0]?.id || nodes[0]?.id || null; reveal(selected);
    for (const n of children(null)) expanded.add(n.id);
  } catch (e) { loadError = 'Could not load hierarchy. Reload to retry. ' + e.message; toast(e.message, true); }
  finally { busy = false; render(); }
})();
