import { api } from '../api.js';
import { app, escapeHtml, field, notify } from '../components.js';
import { t } from '../i18n.js';

const GRAPH_WIDTH = 720;
const GRAPH_HEIGHT = 480;

export async function relationsPage() {
  const [characterData, networkData] = await Promise.all([
    api('/api/characters'),
    api('/api/characters/network'),
  ]);
  let characters = characterData.items || [];
  let network = normalizeNetwork(networkData);
  let selectedId = null;

  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('relations.title')}</h1><p>${t('relations.subtitle')}</p></div></div>
    <div class="card relations-toolbar">
      <div class="relations-actions">
        <button id="relations-extract" class="primary">${t('relations.extract')}</button>
        <button id="relations-organize">${t('relations.organize')}</button>
        <label class="inline-check"><input type="checkbox" id="relations-use-web" checked> ${t('relations.useWeb')}</label>
        <button id="relations-refresh">${t('relations.refresh')}</button>
      </div>
      <p class="muted">${t('relations.organizeHint')}</p>
    </div>
    <div class="relations-layout">
      <section class="card relations-graph-card">
        <div id="relations-graph" class="relations-graph"></div>
      </section>
      <aside class="relations-side">
        <section class="card">
          <h2>${t('relations.list')}</h2>
          <div id="relations-list" class="relations-list"></div>
        </section>
        <section class="card">
          <form id="relation-form" class="relation-form">
            ${field('relations.source', '<select id="relation-source"></select>')}
            ${field('relations.target', '<select id="relation-target"></select>')}
            ${field('relations.label', '<input id="relation-label" maxlength="60">')}
            ${field('relations.detail', '<input id="relation-detail" maxlength="500">')}
            <p id="relation-form-hint" class="muted" hidden>${t('relations.noCharacters')}</p>
            <div class="actions">
              <button type="submit" id="relation-add" class="primary">${t('relations.add')}</button>
            </div>
          </form>
        </section>
      </aside>
    </div>`;

  const graphBox = document.querySelector('#relations-graph');
  const listBox = document.querySelector('#relations-list');
  const form = document.querySelector('#relation-form');
  const sourceSelect = document.querySelector('#relation-source');
  const targetSelect = document.querySelector('#relation-target');
  const labelInput = document.querySelector('#relation-label');
  const detailInput = document.querySelector('#relation-detail');
  const formHint = document.querySelector('#relation-form-hint');
  const addButton = document.querySelector('#relation-add');
  const extractButton = document.querySelector('#relations-extract');
  const organizeButton = document.querySelector('#relations-organize');
  const useWebCheckbox = document.querySelector('#relations-use-web');
  const refreshButton = document.querySelector('#relations-refresh');

  function renderFormOptions() {
    const options = characters.map(character =>
      `<option value="${Number(character.id)}">${escapeHtml(character.name)}</option>`).join('');
    const placeholder = `<option value="">${escapeHtml(t('relations.selectCharacter'))}</option>`;
    const previousSource = sourceSelect.value;
    const previousTarget = targetSelect.value;
    sourceSelect.innerHTML = placeholder + options;
    targetSelect.innerHTML = placeholder + options;
    const available = new Set(characters.map(character => String(character.id)));
    let source = available.has(previousSource) ? previousSource : '';
    let target = available.has(previousTarget) ? previousTarget : '';
    if (!source && characters.length) source = String(characters[0].id);
    if (!target || target === source) {
      const other = characters.find(character => String(character.id) !== source);
      target = other ? String(other.id) : '';
    }
    sourceSelect.value = source;
    targetSelect.value = target;
    const canRelate = characters.length >= 2;
    for (const control of [sourceSelect, targetSelect, labelInput, detailInput, addButton]) {
      control.disabled = !canRelate;
    }
    formHint.hidden = canRelate;
  }

  function renderList() {
    const edges = network.edges;
    if (!edges.length) {
      listBox.innerHTML = `<p class="muted">${t('relations.empty')}</p>`;
      return;
    }
    listBox.innerHTML = edges.map(edge => {
      const active = selectedId !== null
        && (edge.source_id === selectedId || edge.target_id === selectedId);
      const detail = edge.detail
        ? `<p class="relation-detail">${escapeHtml(edge.detail)}</p>`
        : '';
      return `
        <div class="relation-item${active ? ' active' : ''}" data-edge-id="${Number(edge.id)}">
          <div class="relation-summary">
            <span class="relation-endpoints"><strong>${escapeHtml(edge.source_name || '')}</strong>
              <span class="relation-arrow">—[${escapeHtml(edge.label || '')}]→</span>
              <strong>${escapeHtml(edge.target_name || '')}</strong></span>
            ${detail}
          </div>
          <button type="button" class="danger relation-delete" data-delete="${Number(edge.id)}">${t('common.delete')}</button>
        </div>`;
    }).join('');
  }

  function renderGraph() {
    if (!network.nodes.length) {
      graphBox.innerHTML = `<div class="empty"><p>${t('relations.graphEmpty')}</p></div>`;
      return;
    }
    const positions = layoutGraph(network.nodes, network.edges);
    const nodeMap = new Map(network.nodes.map(node => [node.id, node]));
    const selected = selectedId !== null && nodeMap.has(selectedId) ? selectedId : null;
    const related = new Set();
    if (selected !== null) related.add(selected);
    const edgesSvg = network.edges
      .filter(edge => nodeMap.has(edge.source_id) && nodeMap.has(edge.target_id)
        && edge.source_id !== edge.target_id)
      .map(edge => {
        const source = positions.get(edge.source_id);
        const target = positions.get(edge.target_id);
        if (!source || !target) return '';
        const active = selected !== null
          && (edge.source_id === selected || edge.target_id === selected);
        if (active) {
          related.add(edge.source_id);
          related.add(edge.target_id);
        }
        const middleX = (source.x + target.x) / 2;
        const middleY = (source.y + target.y) / 2;
        return `<g class="graph-edge${active ? ' active' : ''}">
            <line x1="${round(source.x)}" y1="${round(source.y)}" x2="${round(target.x)}" y2="${round(target.y)}"></line>
            <text x="${round(middleX)}" y="${round(middleY - 8)}" text-anchor="middle">${escapeHtml(truncate(edge.label || '', 12))}</text>
            <title>${escapeHtml(`${edge.source_name || ''} —[${edge.label || ''}]→ ${edge.target_name || ''}`)}</title>
          </g>`;
      }).join('');
    const nodesSvg = network.nodes.map(node => {
      const position = positions.get(node.id) || { x: GRAPH_WIDTH / 2, y: GRAPH_HEIGHT / 2 };
      const radius = nodeRadius(node);
      const active = node.id === selected;
      const dim = selected !== null && node.id !== selected && !related.has(node.id);
      return `<g class="graph-node${active ? ' active' : ''}${dim ? ' dim' : ''}" data-node-id="${Number(node.id)}" role="button" tabindex="0" aria-label="${escapeHtml(node.name || '')}">
          <title>${escapeHtml(nodeTooltip(node))}</title>
          <circle cx="${round(position.x)}" cy="${round(position.y)}" r="${round(radius)}"></circle>
          <text x="${round(position.x)}" y="${round(position.y + radius + 15)}" text-anchor="middle">${escapeHtml(truncate(node.name || '', 10))}</text>
        </g>`;
    }).join('');
    graphBox.innerHTML = `
      <svg viewBox="0 0 ${GRAPH_WIDTH} ${GRAPH_HEIGHT}" role="img" aria-label="${escapeHtml(t('relations.title'))}"${selected !== null ? ' class="has-selection"' : ''}>
        <g class="graph-edges">${edgesSvg}</g>
        <g class="graph-nodes">${nodesSvg}</g>
      </svg>`;
  }

  async function reload() {
    const [characterData, networkData] = await Promise.all([
      api('/api/characters'),
      api('/api/characters/network'),
    ]);
    characters = characterData.items || [];
    network = normalizeNetwork(networkData);
    if (selectedId !== null && !network.nodes.some(node => node.id === selectedId)) {
      selectedId = null;
    }
    renderGraph();
    renderList();
    renderFormOptions();
  }

  function selectNode(nodeId) {
    selectedId = selectedId === nodeId ? null : nodeId;
    renderGraph();
    renderList();
  }

  graphBox.addEventListener('click', event => {
    const element = event.target.closest('.graph-node');
    if (!element) return;
    const nodeId = Number(element.dataset.nodeId);
    if (!Number.isFinite(nodeId)) return;
    selectNode(nodeId);
  });
  graphBox.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const element = event.target.closest('.graph-node');
    if (!element) return;
    event.preventDefault();
    selectNode(Number(element.dataset.nodeId));
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const sourceId = Number(sourceSelect.value);
    const targetId = Number(targetSelect.value);
    const label = labelInput.value.trim();
    const detail = detailInput.value.trim();
    if (!sourceSelect.value || !targetSelect.value || !Number.isFinite(sourceId)
      || !Number.isFinite(targetId) || sourceId === targetId) {
      notify(t('relations.pickCharacters'), true);
      return;
    }
    if (!label) {
      notify(t('relations.labelRequired'), true);
      return;
    }
    addButton.disabled = true;
    try {
      await api('/api/characters/relations', {
        method: 'POST',
        body: JSON.stringify({ source_id: sourceId, target_id: targetId, label, detail }),
      });
      labelInput.value = '';
      detailInput.value = '';
      await reload();
      notify(t('relations.added'));
    } catch (error) {
      notify(error.message, true);
    } finally {
      if (characters.length >= 2) addButton.disabled = false;
    }
  });

  listBox.addEventListener('click', async event => {
    const button = event.target.closest('[data-delete]');
    if (!button || !confirm(t('relations.confirmDelete'))) return;
    const relationId = Number(button.dataset.delete);
    button.disabled = true;
    try {
      await api(`/api/characters/relations/${relationId}`, { method: 'DELETE' });
      await reload();
      notify(t('relations.deleted'));
    } catch (error) {
      button.disabled = false;
      notify(error.message, true);
    }
  });

  extractButton.addEventListener('click', async () => {
    if (characters.length < 2) {
      notify(t('relations.noCharacters'), true);
      return;
    }
    extractButton.disabled = true;
    try {
      const result = await api('/api/characters/relations/extract', {
        method: 'POST',
        body: JSON.stringify({}),
      });
      await reload();
      const items = result.items || [];
      if (items.length) {
        notify(t('relations.extractDone', { count: items.length, added: result.added ?? 0 }));
      } else {
        notify(t('relations.extractNone'));
      }
    } catch (error) {
      notify(error.message, true);
    } finally {
      extractButton.disabled = false;
    }
  });

  organizeButton.addEventListener('click', async () => {
    organizeButton.disabled = true;
    try {
      const result = await api('/api/characters/organize', {
        method: 'POST',
        body: JSON.stringify({ use_web: useWebCheckbox.checked }),
      });
      const groups = result.groups || [];
      if (!groups.length) {
        notify(t('relations.organizeNone'));
        return;
      }
      const details = groups.map(group => t('relations.organizeDetail', {
        keep: group.keep_name || '',
        merge: (group.merge_names || []).join('、'),
        reason: group.reason || '',
      })).join('\n');
      if (!confirm(t('relations.organizeConfirm', { count: groups.length, details }))) return;
      let mergedGroups = 0;
      let removed = 0;
      for (const group of groups) {
        try {
          const merged = await api('/api/characters/merge', {
            method: 'POST',
            body: JSON.stringify({ keep_id: group.keep_id, merge_ids: group.merge_ids || [] }),
          });
          mergedGroups += 1;
          removed += (merged.merged_ids || []).length;
        } catch (error) {
          notify(error.message, true);
          await reload().catch(() => {});
          return;
        }
      }
      await reload();
      notify(t('relations.organizeMerged', { groups: mergedGroups, removed }));
    } catch (error) {
      notify(error.message, true);
    } finally {
      organizeButton.disabled = false;
    }
  });

  refreshButton.addEventListener('click', async () => {
    refreshButton.disabled = true;
    try {
      await reload();
      notify(t('relations.refreshed'));
    } catch (error) {
      notify(error.message, true);
    } finally {
      refreshButton.disabled = false;
    }
  });

  renderGraph();
  renderList();
  renderFormOptions();
  return () => {};
}

function normalizeNetwork(data) {
  return {
    nodes: Array.isArray(data?.nodes) ? data.nodes : [],
    edges: Array.isArray(data?.edges) ? data.edges : [],
  };
}

function truncate(value, limit) {
  const text = String(value ?? '');
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

function round(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.round(number * 10) / 10 : 0;
}

function nodeRadius(node) {
  const degree = Number(node?.degree);
  return 15 + Math.min(6, Number.isFinite(degree) && degree > 0 ? degree : 0) * 1.6;
}

function nodeTooltip(node) {
  const parts = [String(node?.name || '')];
  if (node?.role) parts.push(String(node.role));
  if (node?.aliases) parts.push(String(node.aliases));
  return parts.join(' · ');
}

function circlePositions(nodes) {
  const centerX = GRAPH_WIDTH / 2;
  const centerY = GRAPH_HEIGHT / 2;
  const positions = new Map();
  const count = nodes.length;
  if (!count) return positions;
  if (count === 1) {
    positions.set(nodes[0].id, { x: centerX, y: centerY });
    return positions;
  }
  if (count > 10) {
    const paddingX = 64;
    const paddingY = 52;
    const columns = Math.ceil(Math.sqrt(count * (GRAPH_WIDTH / GRAPH_HEIGHT)));
    const rows = Math.ceil(count / columns);
    nodes.forEach((node, index) => {
      const column = index % columns;
      const row = Math.floor(index / columns);
      positions.set(node.id, {
        x: paddingX + ((GRAPH_WIDTH - paddingX * 2) * (column + 1)) / (columns + 1),
        y: paddingY + ((GRAPH_HEIGHT - paddingY * 2) * (row + 1)) / (rows + 1),
      });
    });
    return positions;
  }
  const radius = Math.min(GRAPH_WIDTH, GRAPH_HEIGHT) * 0.34;
  nodes.forEach((node, index) => {
    const angle = (Math.PI * 2 * index) / count - Math.PI / 2;
    positions.set(node.id, {
      x: centerX + radius * Math.cos(angle),
      y: centerY + radius * Math.sin(angle),
    });
  });
  return positions;
}

function layoutGraph(nodes, edges) {
  const initial = circlePositions(nodes);
  if (nodes.length < 2) return initial;
  const ids = new Set(nodes.map(node => node.id));
  const links = (edges || []).filter(edge =>
    ids.has(edge.source_id) && ids.has(edge.target_id) && edge.source_id !== edge.target_id);
  if (!links.length) return initial;

  const centerX = GRAPH_WIDTH / 2;
  const centerY = GRAPH_HEIGHT / 2;
  const paddingX = 64;
  const paddingY = 52;
  const items = nodes.map(node => ({ id: node.id, ...initial.get(node.id) }));
  const indexById = new Map(items.map((item, index) => [item.id, index]));
  const optimal = Math.sqrt((GRAPH_WIDTH * GRAPH_HEIGHT) / items.length) * 0.8;
  let temperature = GRAPH_WIDTH / 8;
  for (let step = 0; step < 160; step += 1) {
    const move = items.map(() => ({ dx: 0, dy: 0 }));
    for (let i = 0; i < items.length; i += 1) {
      for (let j = i + 1; j < items.length; j += 1) {
        let dx = items[i].x - items[j].x;
        let dy = items[i].y - items[j].y;
        let distance = Math.hypot(dx, dy);
        if (distance < 0.01) {
          dx = (i % 3) - 1 + 0.1;
          dy = (j % 3) - 1 + 0.1;
          distance = Math.hypot(dx, dy) || 0.1;
        }
        const force = (optimal * optimal) / distance;
        const fx = (dx / distance) * force;
        const fy = (dy / distance) * force;
        move[i].dx += fx;
        move[i].dy += fy;
        move[j].dx -= fx;
        move[j].dy -= fy;
      }
    }
    for (const edge of links) {
      const sourceIndex = indexById.get(edge.source_id);
      const targetIndex = indexById.get(edge.target_id);
      if (sourceIndex === undefined || targetIndex === undefined) continue;
      const dx = items[sourceIndex].x - items[targetIndex].x;
      const dy = items[sourceIndex].y - items[targetIndex].y;
      const distance = Math.max(Math.hypot(dx, dy), 0.01);
      const force = (distance * distance) / optimal;
      const fx = (dx / distance) * force;
      const fy = (dy / distance) * force;
      move[sourceIndex].dx -= fx;
      move[sourceIndex].dy -= fy;
      move[targetIndex].dx += fx;
      move[targetIndex].dy += fy;
    }
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      move[i].dx += (centerX - item.x) * 0.02;
      move[i].dy += (centerY - item.y) * 0.02;
      const length = Math.hypot(move[i].dx, move[i].dy);
      if (length > 0.001) {
        const distance = Math.min(length, temperature);
        item.x += (move[i].dx / length) * distance;
        item.y += (move[i].dy / length) * distance;
      }
      if (!Number.isFinite(item.x)) item.x = centerX;
      if (!Number.isFinite(item.y)) item.y = centerY;
      item.x = Math.min(GRAPH_WIDTH - paddingX, Math.max(paddingX, item.x));
      item.y = Math.min(GRAPH_HEIGHT - paddingY, Math.max(paddingY, item.y));
    }
    temperature = Math.max(temperature * 0.94, 1.5);
  }
  const positions = new Map();
  for (const item of items) {
    positions.set(item.id, { x: item.x, y: item.y });
  }
  return positions;
}
