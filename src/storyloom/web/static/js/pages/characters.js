import { api } from '../api.js';
import { app, escapeHtml, field, notify } from '../components.js';
import { t } from '../i18n.js';

const TEXT_FIELDS = [
  'summary',
  'appearance',
  'personality',
  'background',
  'relationships',
  'voice',
  'notes',
];

export async function charactersPage() {
  const [articleData, characterData] = await Promise.all([
    api('/api/articles'),
    api('/api/characters'),
  ]);
  const articles = articleData.items || [];
  let characters = characterData.items || [];
  let selectedId = null;

  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('characters.title')}</h1><p>${t('characters.subtitle')}</p></div></div>
    <div class="card characters-toolbar">
      <label><span>${t('characters.extractFrom')}</span>
        <select id="characters-article">
          ${articles.map(article => `<option value="${article.id}">${escapeHtml(article.title)}</option>`).join('')}
        </select>
      </label>
      <button id="characters-extract" class="primary">${t('characters.extract')}</button>
      <button id="characters-new">${t('characters.new')}</button>
      <p class="muted">${t('characters.extractHint')}</p>
    </div>
    <div class="characters-layout">
      <section class="card">
        <input id="characters-search" placeholder="${t('common.search')}">
        <div id="characters-list" class="character-list"></div>
      </section>
      <section class="card">
        <form id="character-form" class="character-form">
          ${field('characters.name', '<input id="character-name" required maxlength="120">')}
          ${field('characters.aliases', '<input id="character-aliases" maxlength="300">')}
          ${field('characters.role', '<input id="character-role" maxlength="200">')}
          ${TEXT_FIELDS.map(key => field(`characters.${key}`, `<textarea id="character-${key}" class="short"></textarea>`)).join('')}
          <div class="actions">
            <button type="submit" class="primary">${t('common.save')}</button>
            <button type="button" id="character-delete" class="danger" hidden>${t('common.delete')}</button>
          </div>
        </form>
      </section>
    </div>`;

  const list = document.querySelector('#characters-list');
  const search = document.querySelector('#characters-search');
  const deleteButton = document.querySelector('#character-delete');
  const extractButton = document.querySelector('#characters-extract');

  function renderList() {
    const query = search.value.trim().toLowerCase();
    const visible = characters.filter(character =>
      !query || [character.name, character.aliases, character.role, character.summary]
        .some(value => (value || '').toLowerCase().includes(query)));
    list.innerHTML = visible.length
      ? visible.map(character => `
          <button type="button" class="character-item${character.id === selectedId ? ' active' : ''}" data-id="${character.id}">
            <strong>${escapeHtml(character.name)}</strong>
            <span class="muted">${escapeHtml(character.role || '')}</span>
          </button>`).join('')
      : `<p class="muted">${t('characters.empty')}</p>`;
  }

  function clearForm() {
    selectedId = null;
    document.querySelector('#character-form').reset();
    deleteButton.hidden = true;
    renderList();
  }

  function loadCharacter(character) {
    selectedId = character.id;
    document.querySelector('#character-name').value = character.name || '';
    document.querySelector('#character-aliases').value = character.aliases || '';
    document.querySelector('#character-role').value = character.role || '';
    for (const key of TEXT_FIELDS) {
      document.querySelector(`#character-${key}`).value = character[key] || '';
    }
    deleteButton.hidden = false;
    renderList();
  }

  async function reload() {
    characters = (await api('/api/characters')).items || [];
    if (selectedId !== null) {
      const current = characters.find(character => character.id === selectedId);
      if (current) loadCharacter(current);
      else clearForm();
    } else {
      renderList();
    }
  }

  list.addEventListener('click', event => {
    const button = event.target.closest('.character-item');
    if (!button) return;
    const character = characters.find(item => item.id === Number(button.dataset.id));
    if (character) loadCharacter(character);
  });
  search.addEventListener('input', renderList);
  document.querySelector('#characters-new').addEventListener('click', clearForm);

  document.querySelector('#character-form').addEventListener('submit', async event => {
    event.preventDefault();
    const payload = {
      name: document.querySelector('#character-name').value.trim(),
      aliases: document.querySelector('#character-aliases').value.trim(),
      role: document.querySelector('#character-role').value.trim(),
    };
    for (const key of TEXT_FIELDS) {
      payload[key] = document.querySelector(`#character-${key}`).value.trim();
    }
    if (!payload.name) {
      notify(t('characters.nameRequired'), true);
      return;
    }
    try {
      const saved = selectedId === null
        ? await api('/api/characters', { method: 'POST', body: JSON.stringify(payload) })
        : await api(`/api/characters/${selectedId}`, { method: 'PATCH', body: JSON.stringify(payload) });
      notify(t('characters.saved'));
      selectedId = saved.id;
      characters = (await api('/api/characters')).items || [];
      loadCharacter(saved);
    } catch (error) {
      notify(error.message, true);
    }
  });

  deleteButton.addEventListener('click', async () => {
    if (selectedId === null || !confirm(t('common.confirmDelete'))) return;
    try {
      await api(`/api/characters/${selectedId}`, { method: 'DELETE' });
      notify(t('characters.deleted'));
      clearForm();
      await reload();
    } catch (error) {
      notify(error.message, true);
    }
  });

  extractButton.addEventListener('click', async () => {
    const articleId = document.querySelector('#characters-article').value;
    if (!articleId) {
      notify(t('characters.noArticle'), true);
      return;
    }
    extractButton.disabled = true;
    try {
      const result = await api('/api/characters/extract', {
        method: 'POST',
        body: JSON.stringify({ article_id: Number(articleId) }),
      });
      notify(t('characters.extracted', { count: (result.items || []).length }));
      characters = (await api('/api/characters')).items || [];
      renderList();
      if (result.items?.length) loadCharacter(result.items[0]);
    } catch (error) {
      notify(error.message, true);
    } finally {
      extractButton.disabled = false;
    }
  });

  renderList();
  return () => {};
}
