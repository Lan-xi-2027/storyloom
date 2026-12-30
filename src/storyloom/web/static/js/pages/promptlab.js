import { api } from '../api.js';
import { app, copyText, download, emptyState, escapeHtml, field, notify } from '../components.js';
import { t } from '../i18n.js';

export async function promptlabPage() {
  const [styles, history, settings] = await Promise.all([
    api('/api/promptlab/styles'), api('/api/promptlab/runs'), api('/api/settings'),
  ]);
  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('promptlab.title')}</h1><p>${t('promptlab.subtitle')}</p></div>
      <div class="actions"><button id="new-style">${t('promptlab.newStyle')}</button><button id="export-style">${t('promptlab.exportStyle')}</button><label class="button file-button">${t('promptlab.importStyle')}<input id="style-import" type="file" accept=".yaml,.yml,.json" hidden></label></div></div>
    <details id="style-editor" class="card" hidden><summary><h2>${t('promptlab.newStyle')}</h2></summary><form id="style-form"><div class="form-grid"><label><span>ID</span><input name="id" required pattern="[a-z0-9][a-z0-9-]{0,63}"></label><label><span>${t('promptlab.style')} / 中文</span><input name="name" required></label><label><span>${t('promptlab.style')} / English</span><input name="name_en" required></label></div><label><span>Description</span><textarea name="description" class="short"></textarea></label><div class="prompt-columns"><label><span>${t('promptlab.styleField')} EN</span><textarea name="style"></textarea></label><label><span>${t('promptlab.positive')} EN</span><textarea name="positive"></textarea></label><label><span>${t('promptlab.negative')} EN</span><textarea name="negative"></textarea></label></div><label><span>${t('promptlab.notes')}</span><textarea name="notes" class="short"></textarea></label><div class="actions"><button class="primary" type="submit">${t('common.save')}</button><button id="delete-style" class="danger" type="button" hidden>${t('common.delete')}</button></div></form></details>
    <section class="card prompt-controls"><label><span>${t('articles.source')}</span><textarea id="prompt-source" required></textarea></label>
      <div class="form-grid">${field('promptlab.style', `<select id="prompt-style">${styles.items.map(style => `<option value="${style.id}">${escapeHtml(style.name)} / ${escapeHtml(style.name_en)}</option>`).join('')}</select>`)}
      ${field('promptlab.scenes', '<input id="prompt-count" type="number" min="1" max="12" value="3">')}
      ${field('promptlab.size', '<select id="prompt-size"><option value="1024x1024">1024 × 1024</option><option value="832x1216">832 × 1216</option><option value="1216x832">1216 × 832</option></select>')}</div>
      <label class="check"><input id="show-translation" type="checkbox" ${settings.config.promptlab.show_translation ? 'checked' : ''}>${t('promptlab.translation')}</label>
      <label class="check"><input id="generate-images" type="checkbox">${t('promptlab.generateImages')}</label>
      <button id="generate-prompts" class="primary">${t('promptlab.generate')}</button></section>
    <section id="prompt-results"></section>
    <details class="card"><summary><h2>${t('promptlab.history')}</h2></summary><div class="history-list">${history.items.map(run => `<button class="history-item" data-run="${run.id}"><strong>#${run.id} ${escapeHtml(run.style_name)}</strong><span>${run.scene_count} · ${escapeHtml(run.created_at)}</span></button>`).join('') || emptyState('promptlab.history')}</div></details>`;
  document.querySelector('#generate-prompts').addEventListener('click', generatePrompts);
  document.querySelector('#style-import').addEventListener('change', importStyle);
  const styleSelect = document.querySelector('#prompt-style');
  document.querySelector('#new-style').addEventListener('click', () => openStyleEditor());
  styleSelect.addEventListener('dblclick', () => openStyleEditor(styles.items.find(style => style.id === styleSelect.value)));
  document.querySelector('#export-style').addEventListener('click', () => download(`/api/promptlab/styles/${encodeURIComponent(styleSelect.value)}/export?format=yaml`));
  document.querySelector('#style-form').addEventListener('submit', saveStyle);
  document.querySelector('#delete-style').addEventListener('click', deleteUserStyle);
  document.querySelectorAll('.history-item').forEach(button => button.addEventListener('click', async () => {
    const run = await api(`/api/promptlab/runs/${button.dataset.run}`);
    renderRun(run);
  }));
}

async function generatePrompts(event) {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const [width, height] = document.querySelector('#prompt-size').value.split('x').map(Number);
    const run = await api('/api/promptlab/generate', {
      method: 'POST',
      body: JSON.stringify({
        source: document.querySelector('#prompt-source').value,
        style_id: document.querySelector('#prompt-style').value,
        scene_count: Number(document.querySelector('#prompt-count').value),
        width, height,
        create_image: document.querySelector('#generate-images').checked,
      }),
    });
    renderRun(run);
    if (document.querySelector('#generate-images').checked) await sendRunToImages(run);
  } catch (error) { notify(error.message, true); }
  finally { button.disabled = false; }
}

function renderRun(run) {
  const container = document.querySelector('#prompt-results');
  const translation = document.querySelector('#show-translation').checked;
  container.innerHTML = `<div class="page-heading compact"><h2>${t('promptlab.results')} #${run.id}</h2><div class="actions">
    <select id="export-format" aria-label="${t('common.export')}"><option>json</option><option>csv</option><option>txt</option></select>
    <label class="check"><input id="english-only" type="checkbox">${t('promptlab.exportEnglish')}</label>
    <button id="export-run">${t('common.export')}</button></div></div>
    <div class="prompt-list">${run.items.map(item => promptCard(item, translation, run)).join('')}</div>`;
  container.scrollIntoView({ behavior: 'smooth', block: 'start' });
  document.querySelector('#export-run').addEventListener('click', () => {
    const format = document.querySelector('#export-format').value;
    const english = document.querySelector('#english-only').checked;
    download(`/api/promptlab/runs/${run.id}/export?format=${format}&english_only=${english}`);
  });
  container.querySelectorAll('.copy-field').forEach(button => button.addEventListener('click', () => {
    const item = container.querySelector(`[data-item="${button.dataset.item}"]`);
    copyText(item.querySelector(`[name="${button.dataset.field}"]`).value);
  }));
  container.querySelectorAll('.save-item').forEach(button => button.addEventListener('click', async () => {
    const card = container.querySelector(`[data-item="${button.dataset.item}"]`);
    const payload = Object.fromEntries(['source_quote', 'positive_en', 'negative_en', 'style_en', 'positive_zh', 'negative_zh', 'style_zh', 'notes'].map(name => [name, card.querySelector(`[name="${name}"]`).value]));
    try {
      const saved = await api(`/api/promptlab/items/${button.dataset.item}`, { method: 'PATCH', body: JSON.stringify(payload) });
      card.querySelector('.final-positive').textContent = saved.final_positive;
      notify(t('common.saved'));
    } catch (error) { notify(error.message, true); }
  }));
  container.querySelectorAll('.send-image').forEach(button => button.addEventListener('click', async () => {
    const item = run.items.find(entry => entry.id === Number(button.dataset.item));
    await queueImage(item, run);
  }));
}

function promptCard(item, translation, run) {
  return `<article class="card prompt-card" data-item="${item.id}">
    <header><h3>${t('promptlab.results')} ${item.scene_index}</h3>${item.token_warning ? `<span class="warning" title="${t('promptlab.tokenWarning')}">⚠ ${t('promptlab.tokenWarning')}</span>` : ''}</header>
    <label><span>${t('promptlab.sourceQuote')}</span><textarea name="source_quote" class="short">${escapeHtml(item.source_quote)}</textarea></label>
    <div class="prompt-columns"><label><span>${t('promptlab.positive')} EN</span><textarea name="positive_en">${escapeHtml(item.positive_en)}</textarea></label>
    <label><span>${t('promptlab.negative')} EN</span><textarea name="negative_en">${escapeHtml(item.negative_en)}</textarea></label>
    <label><span>${t('promptlab.styleField')} EN</span><textarea name="style_en">${escapeHtml(item.style_en)}</textarea></label></div>
    ${translation ? `<details class="translation"><summary>${t('promptlab.translation')}</summary><div class="prompt-columns"><label><span>${t('promptlab.positive')} ZH</span><textarea name="positive_zh">${escapeHtml(item.positive_zh)}</textarea></label><label><span>${t('promptlab.negative')} ZH</span><textarea name="negative_zh">${escapeHtml(item.negative_zh)}</textarea></label><label><span>${t('promptlab.styleField')} ZH</span><textarea name="style_zh">${escapeHtml(item.style_zh)}</textarea></label></div></details>` : `<input type="hidden" name="positive_zh" value="${escapeHtml(item.positive_zh)}"><input type="hidden" name="negative_zh" value="${escapeHtml(item.negative_zh)}"><input type="hidden" name="style_zh" value="${escapeHtml(item.style_zh)}">`}
    <label><span>${t('promptlab.finalPositive')}</span><div class="final-positive">${escapeHtml(item.final_positive)}</div></label>
    <label><span>${t('promptlab.notes')}</span><textarea name="notes" class="short">${escapeHtml(item.notes)}</textarea></label>
    <div class="actions wrap"><button class="save-item" data-item="${item.id}">${t('common.save')}</button><button class="copy-field" data-item="${item.id}" data-field="positive_en">${t('promptlab.copyPositive')}</button><button class="copy-field" data-item="${item.id}" data-field="negative_en">${t('promptlab.copyNegative')}</button><button class="copy-field" data-item="${item.id}" data-field="style_en">${t('promptlab.copyStyle')}</button><button class="send-image primary" data-item="${item.id}">${t('promptlab.sendImage')}</button></div></article>`;
}

async function queueImage(item, run) {
  try {
    await api('/api/images/generate', { method: 'POST', body: JSON.stringify({
      prompt_item_id: item.id, run_id: run.id, positive: item.final_positive,
      negative: item.negative_en, width: run.width, height: run.height,
    }) });
    notify(t('images.jobQueued'));
  } catch (error) { notify(error.message, true); }
}

async function sendRunToImages(run) {
  for (const item of run.items) await queueImage(item, run);
}

async function importStyle(event) {
  const file = event.target.files[0];
  if (!file) return;
  const form = new FormData(); form.append('file', file);
  try { await api('/api/promptlab/styles/import', { method: 'POST', body: form }); promptlabPage(); }
  catch (error) { notify(error.message, true); }
}

function openStyleEditor(style = null) {
  const editor = document.querySelector('#style-editor');
  editor.hidden = false;
  editor.open = true;
  const form = document.querySelector('#style-form');
  form.reset();
  for (const name of ['id', 'name', 'name_en', 'description', 'style', 'positive', 'negative', 'notes']) {
    form.elements[name].value = style?.[name] || '';
  }
  form.elements.id.readOnly = Boolean(style);
  document.querySelector('#delete-style').hidden = !style;
  editor.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function saveStyle(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const payload = Object.fromEntries(['id', 'name', 'name_en', 'description', 'style', 'positive', 'negative', 'notes'].map(name => [name, form.elements[name].value]));
  try {
    await api('/api/promptlab/styles', { method: 'POST', body: JSON.stringify(payload) });
    notify(t('common.saved'));
    await promptlabPage();
    document.querySelector('#prompt-style').value = payload.id;
  } catch (error) { notify(error.message, true); }
}

async function deleteUserStyle() {
  const id = document.querySelector('#style-form').elements.id.value;
  if (!id || !confirm(t('common.confirmDelete'))) return;
  try {
    await api(`/api/promptlab/styles/${encodeURIComponent(id)}`, { method: 'DELETE' });
    notify(t('common.deleted'));
    await promptlabPage();
  } catch (error) { notify(error.message, true); }
}
