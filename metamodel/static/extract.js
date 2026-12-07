const $ = id => document.getElementById(id);
let job;
let pollTimer;
let activeSheet = 'Units';

const sheetHints = {
  'Units': 'One row per unit: the smallest piece of the law that carries one rule, condition, exception, deadline or list element.',
  'Relations': 'How units depend on each other. Approving draws these as arrows in the diagram.',
  'Attributes': 'One row per attribute value (addressee, deadline, form, …).',
  'Levels and Layers': 'The part of the law that holds each unit, and its layer in the model.',
  'Level structure': 'The chapter and section hierarchy.',
  'Overlaps': 'Units that rules of two or more articles use, computed from the relations.',
  'Labels': 'The meaning of every code, with its source, and the scope covered.',
  'Review': "Claude's review findings, plus problems found by the application's checks.",
  'Limits': 'Limits of this extraction.',
};

const params = () => new URL(location.href).searchParams;
function setJobInUrl(id) {
  const url = new URL(location.href);
  id ? url.searchParams.set('job', id) : url.searchParams.delete('job');
  history.replaceState(null, '', url);
}
const minutes = seconds => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

function showError(message) {
  $('error').textContent = message;
  $('error').hidden = !message;
}

function setBusy(busy) {
  for (const element of $('extract-form').elements) element.disabled = busy;
  $('progress').hidden = !busy;
}

async function readError(response) {
  try { return (await response.json()).detail || response.statusText; } catch { return response.statusText; }
}

async function start(event) {
  event.preventDefault();
  showError('');
  const name = $('name').value.trim();
  const hasFile = $('file').files.length > 0;
  if (!name) { $('name').focus(); return showError('Give the model a name.'); }
  if (!$('text').value.trim() && !hasFile) { $('text').focus(); return showError('Paste the legal text or upload it first.'); }
  const form = new FormData();
  form.append('name', name);
  form.append('text', $('text').value);
  if (hasFile) form.append('file', $('file').files[0]);
  $('result').hidden = true;
  setBusy(true);
  $('progress-title').textContent = 'Sending the text to Claude…';
  const response = await fetch('/api/extract', {method: 'POST', body: form}).catch(() => null);
  if (!response?.ok) {
    setBusy(false);
    return showError(response ? await readError(response) : 'The server cannot be reached.');
  }
  job = await response.json();
  setJobInUrl(job.id);
  poll();
}

async function poll() {
  clearTimeout(pollTimer);
  const response = await fetch(`/api/extract/${job.id}`).catch(() => null);
  if (!response) { pollTimer = setTimeout(poll, 5000); return; }
  if (!response.ok) { setBusy(false); setJobInUrl(); return showError(await readError(response)); }
  job = await response.json();
  if (job.status === 'running') {
    setBusy(true);
    $('name').value ||= job.name;
    const kb = job.received_chars ? ` · ${(job.received_chars / 1024).toFixed(1)} kB of answer received` : ' · Claude is thinking';
    $('progress-title').textContent = `Claude is extracting compliance units… ${minutes(job.elapsed)}`;
    $('progress-detail').textContent = `Model ${job.model}${kb}. A whole law can take several minutes; reloading this page keeps the run.`;
    pollTimer = setTimeout(poll, 2500);
    return;
  }
  setBusy(false);
  $('name').value ||= job.name;
  if (job.status === 'error') return showError(job.error);
  showResult();
}

function showResult() {
  const law = job.law || {};
  $('result').hidden = false;
  $('result-title').textContent = `${job.name}${law.title ? ` · ${law.title}` : ''}`;
  const c = job.counts;
  const run = job.run ? ` · ${job.run.model}, ${minutes(job.elapsed)}, ${job.run.input_tokens + job.run.output_tokens} tokens` : '';
  $('result-counts').textContent = `${c.units} units · ${c.relations} relations · ${c.attributes} attributes · ${c.levels} levels · ${c.overlaps} overlaps${run}`;
  $('reply').textContent = job.reply || 'No notes.';
  const problems = job.problems || [];
  $('problems').hidden = problems.length === 0;
  $('problems').replaceChildren();
  if (problems.length) {
    const title = document.createElement('strong');
    title.textContent = `The application's checks found ${problems.length} ${problems.length === 1 ? 'problem' : 'problems'}:`;
    const list = document.createElement('ul');
    for (const problem of problems) {
      const li = document.createElement('li'); li.textContent = `${problem.type}: ${problem.message}`; list.append(li);
    }
    $('problems').append(title, list);
  }
  for (const kind of ['xlsx', 'yaml', 'review']) $(`dl-${kind}`).href = `/api/extract/${job.id}/files/${kind}`;
  const approved = Boolean(job.approved_as);
  $('approve').textContent = approved ? 'Open in explorer' : 'Approve and open in explorer';
  $('discard').hidden = approved;
  renderTabs();
}

function allSheets() {
  return {...job.sheets, ...job.review_sheets};
}

function renderTabs() {
  const sheets = allSheets();
  if (!sheets[activeSheet]) activeSheet = 'Units';
  $('tabs').replaceChildren();
  for (const [name, sheet] of Object.entries(sheets)) {
    const tab = document.createElement('button');
    tab.type = 'button';
    tab.className = 'ghost small tab';
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(name === activeSheet));
    tab.textContent = `${name} (${sheet.rows.length})`;
    tab.addEventListener('click', () => { activeSheet = name; renderTabs(); });
    $('tabs').append(tab);
  }
  renderSheet(sheets[activeSheet]);
}

function renderSheet(sheet) {
  $('sheet-hint').textContent = sheetHints[activeSheet] || '';
  const head = document.createElement('tr');
  for (const column of sheet.columns) {
    const th = document.createElement('th'); th.textContent = column; head.append(th);
  }
  $('sheet-head').replaceChildren(head);
  $('sheet-rows').replaceChildren();
  if (!sheet.rows.length) {
    const tr = document.createElement('tr'); const td = document.createElement('td');
    td.colSpan = sheet.columns.length || 1; td.textContent = 'No rows.'; tr.append(td); $('sheet-rows').append(tr);
    return;
  }
  for (const row of sheet.rows) {
    const tr = document.createElement('tr');
    for (const value of row) {
      const td = document.createElement('td'); td.textContent = value ?? ''; tr.append(td);
    }
    $('sheet-rows').append(tr);
  }
}

async function approve() {
  if (job.approved_as) { location.href = `/?law=${encodeURIComponent(job.approved_as)}`; return; }
  $('approve').disabled = true;
  const response = await fetch(`/api/extract/${job.id}/approve`, {method: 'POST'}).catch(() => null);
  $('approve').disabled = false;
  if (!response?.ok) return showError(response ? await readError(response) : 'The server cannot be reached.');
  const {id} = await response.json();
  location.href = `/?law=${encodeURIComponent(id)}`;
}

async function discard() {
  if (!confirm('Discard this result? It cannot be restored.')) return;
  await fetch(`/api/extract/${job.id}`, {method: 'DELETE'}).catch(() => null);
  job = undefined;
  setJobInUrl();
  $('result').hidden = true;
}

$('extract-form').addEventListener('submit', start);
$('approve').addEventListener('click', approve);
$('discard').addEventListener('click', discard);

fetch('/api/extract/config').then(r => r.json()).then(config => {
  $('model-name').textContent = `${config.model} (credentials: ${config.credentials || 'none'})`;
  $('key-notice').hidden = config.has_key;
}).catch(() => {});

const resume = params().get('job');
if (resume) { job = {id: resume}; poll(); }
