const $ = id => document.getElementById(id);
let mermaid;
let data;
let revision = 0;
let pngUrl;
let pageSize = Number($('page-size').value);
let pageOffset = 0;
let selectedUnitId;
let zoom = 0;
let loadToken = 0;
const openGroups = new Set(['layers']);
const layerColors = {
  ASSESSMENT: {fill:'#eeeaff',stroke:'#7662c4',text:'#30275d'},
  CONDITION: {fill:'#e4f3f3',stroke:'#3d8a8a',text:'#1d4545'},
  CONSEQUENCE: {fill:'#fff0df',stroke:'#c77b36',text:'#593512'},
  CONTROL: {fill:'#e5f5ec',stroke:'#4b9870',text:'#204532'},
  CORE: {fill:'#e3ebf5',stroke:'#1e3a5f',text:'#13263f'},
  EVIDENCE: {fill:'#fff6d8',stroke:'#b28c25',text:'#51400d'},
  EXCEPTION: {fill:'#ffeaeb',stroke:'#c46670',text:'#5c2930'},
  IMPLEMENTATION: {fill:'#f1eafd',stroke:'#8a66b5',text:'#3d2c54'},
  PROPERTY: {fill:'#eef0f3',stroke:'#7b8592',text:'#343b45'},
};
// Labels go inside Mermaid quotes, where most characters show as typed. Swap only the
// few that would end the quote, be read as an entity/markdown, or be shown escaped.
const labelSwaps = {'"': "'", '`': "'", '&': '＆', '<': '‹', '>': '›', '#': '＃', '*': '∗'};
const label = value => String(value).replace(/\s+/g, ' ').replace(/["`&<>#*]/g, c => labelSwaps[c]);
// Cut long summaries at a word boundary and mark the cut.
const shorten = (text, max = 90) => {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  return `${cut.slice(0, cut.lastIndexOf(' ') > max * 0.6 ? cut.lastIndexOf(' ') : max).replace(/[\s,;:.]+$/, '')}…`;
};
const node = (id, text) => `${id}["${label(text)}"]`;
const layerClass = layer => `layer_${layer.toLowerCase()}`;
const meaning = (group, code) => data?.labels?.[group]?.[code]?.meaning || '';
// A level and all its sub-levels, so a chapter filter also shows its sections' units.
function levelWithChildren(level) {
  const found = new Set([level]);
  for (let grew = true; grew;) {
    grew = false;
    for (const l of data.levels) if (found.has(l.parent) && !found.has(l.level)) { found.add(l.level); grew = true; }
  }
  return found;
}
const filters = [['level', 'levels'], ['layer', 'layers'], ['concept', 'concepts'], ['test', 'tests']];
const colorForLayer = layer => layerColors[layer] || {fill:'#edf1f3',stroke:'#74838d',text:'#34434c'};

function renderLegend(units) {
  const legend = $('legend');
  legend.replaceChildren();
  const layers = [...new Set(units.map(unit => unit.layer))];
  legend.hidden = $('view').value !== 'units' || layers.length === 0;
  for (const layer of layers) {
    const color = colorForLayer(layer);
    const item = document.createElement('span');
    item.className = 'legend-item';
    const swatch = document.createElement('span');
    swatch.className = 'legend-swatch';
    swatch.style.backgroundColor = color.fill;
    swatch.style.borderColor = color.stroke;
    const name = document.createElement('span');
    name.textContent = layer;
    item.title = meaning('layers', layer);
    item.append(swatch, name);
    legend.append(item);
  }
}

function positionTooltip(x, y) {
  const tooltip = $('tooltip');
  const margin = 12;
  tooltip.style.left = `${Math.max(margin, Math.min(x + 14, window.innerWidth - tooltip.offsetWidth - margin))}px`;
  tooltip.style.top = `${Math.max(margin, Math.min(y + 14, window.innerHeight - tooltip.offsetHeight - margin))}px`;
}

function showTooltip(unit, x, y) {
  const tooltip = $('tooltip');
  tooltip.replaceChildren();
  const title = document.createElement('h3');
  title.textContent = unit.id;
  const provision = document.createElement('p');
  provision.textContent = unit.provision || '';
  const summary = document.createElement('p');
  summary.textContent = unit.summary;
  const explained = document.createElement('pre');
  explained.textContent = filters
    .map(([field, group]) => meaning(group, unit[field]) && `${field} ${unit[field]}: ${meaning(group, unit[field])}`)
    .filter(Boolean).join('\n');
  const more = document.createElement('p');
  more.className = 'tooltip-more';
  more.textContent = 'Click for all labels and attributes.';
  tooltip.append(title, provision, summary, explained, more);
  tooltip.hidden = false;
  positionTooltip(x, y);
}

function connectUnitTooltips(svg, visible) {
  const unitsByToken = new Map(visible.map((unit, index) => [`U${index}`, unit]));
  for (const element of svg.querySelectorAll('g.node')) {
    const token = element.id.match(/^flowchart-(U\d+)-/)?.[1];
    const unit = unitsByToken.get(token);
    if (!unit) continue;

    const description = `${unit.id} · ${unit.provision || ''} · ${unit.summary}`;
    element.setAttribute('tabindex', '0');
    element.setAttribute('aria-label', `${unit.id}, focus or hover to inspect attributes, press Enter to show its labels`);
    element.style.cursor = 'pointer';
    const nativeTitle = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    nativeTitle.textContent = description;
    element.prepend(nativeTitle);
    element.addEventListener('pointerenter', event => showTooltip(unit, event.clientX, event.clientY));
    element.addEventListener('pointermove', event => positionTooltip(event.clientX, event.clientY));
    element.addEventListener('pointerleave', () => { $('tooltip').hidden = true; });
    element.addEventListener('focus', () => {
      const bounds = element.getBoundingClientRect();
      showTooltip(unit, bounds.left + bounds.width / 2, bounds.top + bounds.height / 2);
    });
    element.addEventListener('blur', () => { $('tooltip').hidden = true; });
    element.addEventListener('click', () => selectUnit(unit));
    element.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); selectUnit(unit); }
    });
  }
}

function connectLevelTooltips(svg, matches) {
  const levelsByToken = new Map(data.levels.map((level, index) => [`L${index}`, level]));
  for (const element of svg.querySelectorAll('g.node')) {
    const token = element.id.match(/^flowchart-(L\d+)-/)?.[1];
    const level = levelsByToken.get(token);
    if (!level) continue;

    const within = levelWithChildren(level.level);
    const units = matches.filter(unit => within.has(unit.level));
    const direct = units.filter(unit => unit.level === level.level).length;
    const tooltip = $('tooltip');
    const description = `${level.number} ${level.level}; ${units.length} matching units`;
    element.setAttribute('tabindex', '0');
    element.setAttribute('aria-label', `${description}, press Enter to show its units`);
    element.style.cursor = 'pointer';
    const open = () => {
      $('level').value = level.level;
      $('view').value = 'units';
      pageOffset = 0;
      render();
    };
    element.addEventListener('click', open);
    element.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); }
    });
    const nativeTitle = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    nativeTitle.textContent = description;
    element.prepend(nativeTitle);

    const show = (x, y) => {
      tooltip.replaceChildren();
      const title = document.createElement('h3');
      title.textContent = `${level.number} ${level.level}`;
      const parent = document.createElement('p');
      parent.textContent = level.parent ? `Parent: ${level.parent}` : 'Top-level chapter';
      const explanation = document.createElement('p');
      explanation.textContent = meaning('levels', level.level);
      const count = document.createElement('p');
      count.textContent = `${units.length} matching ${units.length === 1 ? 'unit' : 'units'}` +
        (within.size > 1 ? ` (${direct} in this level, ${units.length - direct} in its sub-levels)` : '') +
        '. Click to show them as units.';
      const list = document.createElement('pre');
      list.textContent = units.length
        ? units.slice(0, 8).map(unit => `${unit.id} · ${unit.provision}`).join('\n') +
          (units.length > 8 ? `\n… and ${units.length - 8} more` : '')
        : 'No matching units in this level.';
      tooltip.append(title, parent, explanation, count, list);
      tooltip.hidden = false;
      positionTooltip(x, y);
    };

    element.addEventListener('pointerenter', event => show(event.clientX, event.clientY));
    element.addEventListener('pointermove', event => positionTooltip(event.clientX, event.clientY));
    element.addEventListener('pointerleave', () => { tooltip.hidden = true; });
    element.addEventListener('focus', () => {
      const bounds = element.getBoundingClientRect();
      show(bounds.left + bounds.width / 2, bounds.top + bounds.height / 2);
    });
    element.addEventListener('blur', () => { tooltip.hidden = true; });
  }
}

async function createPngUrl(svg) {
  const {width, height} = svg.viewBox.baseVal;
  if (!width || !height) throw new Error('The diagram has no exportable dimensions.');

  const clone = svg.cloneNode(true);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  clone.setAttribute('width', String(width));
  clone.setAttribute('height', String(height));
  const svgUrl = URL.createObjectURL(new Blob(
    [new XMLSerializer().serializeToString(clone)],
    {type:'image/svg+xml;charset=utf-8'},
  ));

  try {
    const image = new Image();
    image.src = svgUrl;
    await image.decode();
    const scale = 2;
    const canvas = document.createElement('canvas');
    canvas.width = Math.ceil(width * scale);
    canvas.height = Math.ceil(height * scale);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Could not create an image canvas.');
    context.fillStyle = '#fff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const png = await new Promise((resolve, reject) => {
      canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('PNG encoding failed.')), 'image/png');
    });
    return URL.createObjectURL(png);
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}

function render() {
  const current = ++revision;
  $('tooltip').hidden = true;
  const pngDownload = $('download-png');
  pngDownload.removeAttribute('href');
  pngDownload.setAttribute('aria-disabled', 'true');
  pngDownload.setAttribute('tabindex', '-1');
  if (pngUrl) {
    URL.revokeObjectURL(pngUrl);
    pngUrl = undefined;
  }
  $('diagram').classList.toggle('hierarchy-view', $('view').value === 'levels');
  const levelView = $('view').value === 'levels';
  const term = $('search').value.trim().toLowerCase();
  renderFilterHelp();
  const levels = $('level').value ? levelWithChildren($('level').value) : null;
  const matches = data.units.filter(u =>
    (!levels || levels.has(u.level)) &&
    filters.every(([field]) => field === 'level' || !$(field).value || u[field] === $(field).value) &&
    `${u.id} ${u.provision || ''} ${u.summary}`.toLowerCase().includes(term));
  const visibleUnits = matches.slice(pageOffset, pageOffset + pageSize);
  renderLegend(visibleUnits);
  $('page-size').closest('label').hidden = levelView;
  $('diagram-action').textContent = levelView ? 'Click a level to show its units.' : 'Click a unit to see its labels.';
  $('previous').hidden = $('view').value !== 'units' || pageOffset === 0;
  $('next').hidden = $('view').value !== 'units' || pageOffset + pageSize >= matches.length;
  $('previous').disabled = pageOffset === 0;
  $('next').disabled = pageOffset + pageSize >= matches.length;
  $('rows').replaceChildren();
  for (const u of matches) {
    const tr = document.createElement('tr');
    for (const value of [u.id, u.summary, u.layer]) {
      const td = document.createElement('td'); td.textContent = value; tr.append(td);
    }
    const details = document.createElement('details');
    const summary = document.createElement('summary'); summary.textContent = 'Attributes';
    const pre = document.createElement('pre'); pre.textContent = JSON.stringify(u, null, 2);
    details.append(summary, pre); tr.children[1].append(details); $('rows').append(tr);
    tr.dataset.unit = u.id;
    tr.classList.toggle('selected', u.id === selectedUnitId);
    tr.addEventListener('click', event => { if (!event.target.closest('details')) selectUnit(u); });
  }
  const lines = ['flowchart LR'];
  if ($('view').value === 'levels') {
    const ids = new Map(data.levels.map((l,i) => [l.level, `L${i}`]));
    for (const l of data.levels) {
      const within = levelWithChildren(l.level);
      const count = matches.filter(u => within.has(u.level)).length;
      lines.push(node(ids.get(l.level), `${l.number} ${l.level} (${count} ${count === 1 ? 'unit' : 'units'})`));
      if (l.parent && ids.has(l.parent)) lines.push(`${ids.get(l.parent)} --> ${ids.get(l.level)}`);
    }
  } else {
    const ids = new Map(visibleUnits.map((u,i) => [u.id, `U${i}`]));
    const layers = [...new Set(visibleUnits.map(u => u.layer))];
    for (const [i, layer] of layers.entries()) {
      lines.push(`subgraph G${i}["${label(layer)}"]`);
      for (const u of visibleUnits.filter(u => u.layer === layer)) lines.push(node(ids.get(u.id), `${u.id}: ${shorten(u.summary)}`));
      lines.push('end');
    }
    for (const e of data.edges) if (ids.has(e.source) && ids.has(e.target)) {
      lines.push(`${ids.get(e.source)} -->|${e.relation}| ${ids.get(e.target)}`);
    }
    for (const layer of layers) {
      const color = colorForLayer(layer);
      lines.push(`classDef ${layerClass(layer)} fill:${color.fill},stroke:${color.stroke},color:${color.text},stroke-width:1.5px`);
    }
    for (const unit of visibleUnits) lines.push(`class ${ids.get(unit.id)} ${layerClass(unit.layer)}`);
  }
  const source = lines.join('\n'); $('source').textContent = source;
  const start = matches.length ? pageOffset + 1 : 0;
  const end = Math.min(pageOffset + pageSize, matches.length);
  $('status').textContent = `${data.law} · ${data.units.length} units · ${data.levels.length} levels · ${data.edges.length} explicit relations · ${matches.length} matching units${$('view').value === 'units' ? ` · showing ${start}–${end}` : ''}`;
  $('clear-filters').disabled = isDefaultState();
  if (lines.length === 1) {
    $('diagram').textContent = `No units match ${activeFilters().join(' + ') || 'the filters'}. Use Reset all filters to start again.`;
    return;
  }
  if (!mermaid) { $('diagram').textContent = 'Mermaid could not load. Check internet access to cdn.jsdelivr.net, then refresh. The unit table and source remain available.'; return; }
  mermaid.render(`graph${current}`, source).then(({svg}) => {
    if (current === revision) {
      $('diagram').innerHTML = svg;
      applyZoom();
      if ($('view').value === 'units') connectUnitTooltips($('diagram'), visibleUnits);
      else connectLevelTooltips($('diagram'), matches);
      createPngUrl($('diagram').querySelector('svg')).then(url => {
        if (current !== revision) {
          URL.revokeObjectURL(url);
          return;
        }
        pngUrl = url;
        pngDownload.href = url;
        pngDownload.download = `${data.law}-metamodel.png`;
        pngDownload.removeAttribute('aria-disabled');
        pngDownload.removeAttribute('tabindex');
      }).catch(error => {
        if (current === revision) $('status').textContent = `PNG preparation failed: ${error.message}`;
      });
    }
  }).catch(error => { if (current === revision) $('diagram').textContent = `Diagram error: ${error.message}`; });
}

// ---- Labels panel -------------------------------------------------------
const groupTitle = key => key.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
const labelId = (group, code) => `label-${group}-${String(code).replace(/[^A-Za-z0-9_-]/g, '_')}`;
const valueText = value => Array.isArray(value) ? value.join(', ')
  : value && typeof value === 'object' ? JSON.stringify(value) : String(value);

// Labels a unit uses: its codes, the relations it has, and the attributes it sets.
function unitLabelRefs(unit) {
  const refs = [];
  for (const [field, group] of filters) {
    if (unit[field] !== undefined) refs.push({group, code: unit[field], heading: groupTitle(field)});
  }
  for (const relation of data.relation_types) {
    if (unit[relation]?.length) refs.push({group: 'relations', code: relation.toUpperCase(), heading: 'Relation', value: unit[relation]});
  }
  for (const code of Object.keys(data.labels?.attributes || {})) {
    const field = code.toLowerCase();
    if (unit[field] !== undefined) refs.push({group: 'attributes', code, heading: 'Attribute', value: unit[field]});
  }
  return refs;
}

function usageCount(group, code) {
  const field = filters.find(([, g]) => g === group)?.[0];
  if (field) return data.units.filter(u => u[field] === code).length;
  if (group === 'relations') return data.edges.filter(e => e.relation === code.toLowerCase()).length;
  if (group === 'attributes') return data.units.filter(u => u[code.toLowerCase()] !== undefined).length;
  return undefined;
}

function renderLabels() {
  $('labels-title').textContent = `Labels · ${data.law}`;
  const container = $('label-groups');
  container.replaceChildren();
  // Layers is open by default, so list it last: the closed categories stay visible above it.
  const groups = Object.entries(data.labels || {}).sort(([a], [b]) => (a === 'layers') - (b === 'layers'));
  for (const [group, entries] of groups) {
    if (!entries || typeof entries !== 'object') continue;
    const details = document.createElement('details');
    details.className = 'label-group';
    details.dataset.group = group;
    details.open = openGroups.has(group);
    details.addEventListener('toggle', () => {
      if ($('labels-search').value.trim()) return;
      details.open ? openGroups.add(group) : openGroups.delete(group); });
    const summary = document.createElement('summary');
    const name = document.createElement('span'); name.textContent = groupTitle(group);
    const count = document.createElement('span'); count.className = 'count'; count.textContent = Object.keys(entries).length;
    summary.append(name, count);
    details.append(summary);
    const field = filters.find(([, g]) => g === group)?.[0];
    for (const [code, entry] of Object.entries(entries)) {
      const item = document.createElement('div');
      item.className = 'label-item';
      item.id = labelId(group, code);
      item.dataset.code = code;
      const head = document.createElement('div'); head.className = 'label-code';
      const codeText = document.createElement('span'); codeText.textContent = code;
      head.append(codeText);
      const used = usageCount(group, code);
      if (used !== undefined) {
        const small = document.createElement('small');
        small.textContent = group === 'relations' ? `${used} links` : `${used} units`;
        head.append(small);
      }
      item.append(head);
      const text = document.createElement('p'); text.textContent = entry?.meaning ?? valueText(entry);
      item.append(text);
      if (entry?.source) {
        const source = document.createElement('p'); source.className = 'source'; source.textContent = `Source: ${entry.source}`;
        item.append(source);
      }
      if (field && used) {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'ghost small';
        button.textContent = 'Show these units';
        button.addEventListener('click', () => {
          clearFilters();
          $(field).value = code;
          pageOffset = 0;
          render();
        });
        item.append(button);
      }
      details.append(item);
    }
    container.append(details);
  }
  renderSelectedUnit();
  filterLabels();
}

function renderSelectedUnit() {
  const box = $('selected-unit');
  box.replaceChildren();
  for (const item of document.querySelectorAll('.label-item.related')) item.classList.remove('related');
  const unit = data.units.find(u => u.id === selectedUnitId);
  box.hidden = !unit;
  if (!unit) return;
  const head = document.createElement('div'); head.className = 'labels-head';
  const title = document.createElement('h3'); title.textContent = `${unit.id} · ${unit.provision || ''}`;
  const clear = document.createElement('button');
  clear.type = 'button'; clear.className = 'ghost icon'; clear.textContent = '×';
  clear.setAttribute('aria-label', 'Clear selected unit');
  clear.addEventListener('click', () => selectUnit(undefined));
  head.append(title, clear);
  const summary = document.createElement('p'); summary.textContent = unit.summary;
  const list = document.createElement('dl');
  for (const ref of unitLabelRefs(unit)) {
    const term = document.createElement('dt');
    const jump = document.createElement('button');
    jump.type = 'button';
    jump.textContent = `${ref.heading}: ${ref.code}`;
    jump.title = 'Show in the labels list';
    jump.addEventListener('click', () => revealLabel(ref.group, ref.code));
    term.append(jump);
    if (ref.value !== undefined) term.append(` = ${valueText(ref.value)}`);
    const definition = document.createElement('dd');
    definition.textContent = meaning(ref.group, ref.code) || 'No label meaning given.';
    list.append(term, definition);
    document.getElementById(labelId(ref.group, ref.code))?.classList.add('related');
  }
  box.append(head, summary, list);
}

function selectUnit(unit) {
  $('tooltip').hidden = true;
  selectedUnitId = unit?.id;
  for (const row of $('rows').children) row.classList.toggle('selected', row.dataset.unit === selectedUnitId);
  if (unit) {
    setLabelsOpen(true);
    // Open the categories that hold this unit's labels.
    for (const ref of unitLabelRefs(unit)) openGroups.add(ref.group);
    for (const details of document.querySelectorAll('.label-group')) details.open = openGroups.has(details.dataset.group);
  }
  renderSelectedUnit();
  if (unit) $('labels-scroll').scrollTop = 0;
}

function revealLabel(group, code) {
  const item = document.getElementById(labelId(group, code));
  if (!item) return;
  $('labels-search').value = '';
  filterLabels();
  item.closest('details').open = true;
  for (const active of document.querySelectorAll('.label-item.active')) active.classList.remove('active');
  item.classList.add('active');
  item.scrollIntoView({block: 'center', behavior: 'smooth'});
}

function filterLabels() {
  const term = $('labels-search').value.trim().toLowerCase();
  for (const details of document.querySelectorAll('.label-group')) {
    let shown = 0;
    for (const item of details.querySelectorAll('.label-item')) {
      const match = !term || item.textContent.toLowerCase().includes(term) || details.dataset.group.includes(term);
      item.hidden = !match;
      if (match) shown++;
    }
    details.hidden = shown === 0;
    if (term) details.open = true;
    else details.open = openGroups.has(details.dataset.group);
  }
}

function setAllGroups(open) {
  for (const details of document.querySelectorAll('.label-group')) {
    details.open = open;
    open ? openGroups.add(details.dataset.group) : openGroups.delete(details.dataset.group);
  }
}

function setLabelsOpen(open) {
  $('workspace').classList.toggle('labels-closed', !open);
  $('labels-toggle').textContent = open ? 'Hide labels' : 'Show labels';
  $('labels-toggle').setAttribute('aria-expanded', String(open));
  localStorage.setItem('labels-open', String(open));
}

// Zoom: 0 fits the diagram to the box; otherwise a scale of its natural size.
function applyZoom() {
  const svg = $('diagram').querySelector('svg');
  $('zoom-level').textContent = zoom ? `${Math.round(zoom * 100)}%` : 'Fit';
  if (!svg) return;
  if (!zoom) {
    svg.style.removeProperty('width');
    svg.style.removeProperty('max-width');
    return;
  }
  svg.style.setProperty('width', `${svg.viewBox.baseVal.width * zoom}px`, 'important');
  svg.style.setProperty('max-width', 'none', 'important');
}

function changeZoom(step) {
  const svg = $('diagram').querySelector('svg');
  // Start from the size the diagram is drawn at now, so the first step is smooth.
  const current = zoom || (svg ? svg.getBoundingClientRect().width / svg.viewBox.baseVal.width : 1);
  zoom = step ? Math.min(3, Math.max(0.25, Math.round((current + step) * 4) / 4)) : 0;
  applyZoom();  $('clear-filters').disabled = isDefaultState();
}

function activeFilters() {
  const active = filters.filter(([field]) => $(field).value).map(([field]) => `${field} ${$(field).value}`);
  if ($('search').value.trim()) active.push(`search "${$('search').value.trim()}"`);
  return active;
}

// True when everything except the law is at its default, so there is nothing to reset.
function isDefaultState() {
  return !activeFilters().length && $('view').value === 'units' && $('page-size').value === '24' && !zoom && pageOffset === 0;
}

// Reset every control except the law: view, units per page, filters, search, page and zoom.
function resetAll() {
  clearFilters();
  $('view').value = 'units';
  $('page-size').value = '24';
  pageSize = 24;
  zoom = 0;
  applyZoom();
  render();
}

function clearFilters() {
  for (const [field] of filters) $(field).value = '';
  $('search').value = '';
  pageOffset = 0;
}

function renderFilterHelp() {
  const help = $('filter-help');
  help.replaceChildren();
  for (const [field, group] of filters) {
    const code = $(field).value;
    if (!code) continue;
    const term = document.createElement('dt');
    term.textContent = `${field[0].toUpperCase()}${field.slice(1)} · ${code}`;
    const definition = document.createElement('dd');
    definition.textContent = meaning(group, code) || 'No label meaning given.';
    help.append(term, definition);
  }
  help.hidden = help.childElementCount === 0;
}

function fillFilters() {
  const levelNumbers = new Map(data.levels.map(level => [level.level, level.number]));
  for (const [field, group] of filters) {
    const select = $(field);
    select.replaceChildren(select.options[0]);
    select.value = '';
    // Use the labels file for the codes and their order; keep any extra code found in the units.
    const codes = [...new Set([...Object.keys(data.labels?.[group] || {}), ...data.units.map(u => u[field])])];
    const used = new Set(data.units.map(u => u[field]));
    for (const code of codes) {
      const option = document.createElement('option');
      option.value = code;
      const within = field === 'level' ? levelWithChildren(code) : new Set([code]);
      const count = data.units.filter(u => within.has(u[field])).length;
      option.textContent = `${field === 'level' && levelNumbers.has(code) ? `${levelNumbers.get(code)} ` : ''}${code} (${count})`;
      option.title = meaning(group, code);
      if (!used.has(code) && field !== 'level') option.disabled = true;
      select.append(option);
    }
  }
}

// Built-in laws, then the models approved in Extract Compliance Units.
async function fillLaws() {
  const response = await fetch('/api/laws');
  if (!response.ok) return;
  const laws = await response.json();
  const select = $('law');
  const builtIn = document.createElement('optgroup'); builtIn.label = 'Built-in laws';
  const mine = document.createElement('optgroup'); mine.label = 'My models';
  const shortNames = {FADP: 'FADP / DSG', GDPR: 'GDPR'};
  for (const law of laws) {
    const option = document.createElement('option');
    option.value = law.id;
    option.textContent = shortNames[law.id] || law.name;
    option.title = law.name;
    (law.custom ? mine : builtIn).append(option);
  }
  select.replaceChildren(builtIn, ...(mine.children.length ? [mine] : []));
}

async function loadLaw(law) {
  const token = ++loadToken;
  $('status').textContent = `Loading ${law}…`;
  const response = await fetch(`/api/model?law=${encodeURIComponent(law)}`);
  if (!response.ok) throw new Error(`Model request failed (${response.status})`);
  const loaded = await response.json();
  // Ignore a slower answer for a law the user has already switched away from.
  if (token !== loadToken) return;
  data = loaded;
  $('eyebrow').textContent = `${data.name} · Structured legal knowledge`;
  $('delete-model').hidden = !data.custom;
  $('search').value = '';
  pageOffset = 0;
  fillFilters();
  selectedUnitId = undefined;
  renderLabels();
  const url = new URL(location.href);
  url.searchParams.set('law', law);
  history.replaceState(null, '', url);
  render();
}

try {
  try {
    ({default: mermaid} = await import('https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.esm.min.mjs'));
    mermaid.initialize({startOnLoad:false, securityLevel:'strict', theme:'base',
      themeVariables:{primaryColor:'#f1f4f8', primaryBorderColor:'#9aabc2', primaryTextColor:'#1c2430', lineColor:'#7d8897',
        clusterBkg:'#fafbfc', clusterBorder:'#d5dbe3', edgeLabelBackground:'#fafbfc', titleColor:'#46505e'}, htmlLabels:false, flowchart:{htmlLabels:false}, maxEdges:2000});
  } catch (error) { console.error(error); }
  for (const id of ['view', 'level', 'layer', 'concept', 'test', 'page-size']) $(id).addEventListener('change', () => {
    pageOffset = 0;
    pageSize = Number($('page-size').value);
    render();
  });
  $('clear-filters').addEventListener('click', resetAll);
  $('zoom-in').addEventListener('click', () => changeZoom(0.25));
  $('zoom-out').addEventListener('click', () => changeZoom(-0.25));
  $('zoom-fit').addEventListener('click', () => changeZoom(0));
  $('labels-toggle').addEventListener('click', () => setLabelsOpen($('workspace').classList.contains('labels-closed')));
  $('labels-close').addEventListener('click', () => setLabelsOpen(false));
  $('labels-search').addEventListener('input', filterLabels);
  $('labels-expand').addEventListener('click', () => setAllGroups(true));
  $('labels-collapse').addEventListener('click', () => setAllGroups(false));
  setLabelsOpen(localStorage.getItem('labels-open') !== 'false');
  $('law').addEventListener('change', () => loadLaw($('law').value).catch(error => { $('status').textContent = error.message; }));
  $('search').addEventListener('input', () => {
    pageOffset = 0;
    render();
  });
  $('previous').addEventListener('click', () => {
    pageOffset = Math.max(0, pageOffset - pageSize);
    render();
  });
  $('next').addEventListener('click', () => {
    pageOffset += pageSize;
    render();
  });
  $('download').addEventListener('click', () => {
    const url = URL.createObjectURL(new Blob([$('source').textContent], {type:'text/plain'}));
    const a = document.createElement('a'); a.href = url; a.download = `${data.law}-metamodel.mmd`; a.click(); URL.revokeObjectURL(url);
  });
  $('delete-model').addEventListener('click', async () => {
    if (!data?.custom || !confirm(`Delete the model "${data.name}"? Its files in data/custom/${data.law} are removed.`)) return;
    const response = await fetch(`/api/models/${encodeURIComponent(data.law)}`, {method: 'DELETE'});
    if (!response.ok) { $('status').textContent = `Delete failed (${response.status})`; return; }
    await fillLaws();
    $('law').value = 'FADP';
    await loadLaw('FADP');
  });
  await fillLaws().catch(error => console.error(error));
  const requested = new URL(location.href).searchParams.get('law')?.toUpperCase();
  if ([...$('law').options].some(option => option.value === requested)) $('law').value = requested;
  await loadLaw($('law').value);
} catch (error) { $('status').textContent = error.message; }
