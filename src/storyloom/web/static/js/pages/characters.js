import { api } from '../api.js';
import { app, escapeHtml, field, notify } from '../components.js';
import { t } from '../i18n.js';

const TEXT_FIELDS = [
  'summary',
  'appearance',
  'outfit',
  'personality',
  'background',
  'relationships',
  'voice',
  'catchphrases',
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
      <div class="article-picker">
        <div class="article-picker-head">
          <span>${t('characters.articlePicker')}</span>
          <label class="inline-check"><input type="checkbox" id="characters-all"> ${t('characters.allArticles')}</label>
        </div>
        <div id="characters-articles" class="article-checks">
          ${articles.length ? articles.map(article => `
            <label class="article-check"><input type="checkbox" class="character-article" value="${article.id}"> <span>${escapeHtml(article.title)}</span></label>`).join('')
            : `<p class="muted">${t('characters.noArticles')}</p>`}
        </div>
      </div>
      <div class="characters-actions">
        <button id="characters-extract" class="primary">${t('characters.extract')}</button>
        <button id="characters-new">${t('characters.new')}</button>
      </div>
      <div class="characters-organize">
        <button id="characters-organize">${t('relations.organize')}</button>
        <label class="inline-check"><input type="checkbox" id="characters-use-web" checked> ${t('relations.useWeb')}</label>
      </div>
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
          ${field('characters.age', '<input id="character-age" maxlength="100">')}
          ${field('characters.gender', '<input id="character-gender" maxlength="100">')}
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
  const organizeButton = document.querySelector('#characters-organize');
  const useWebCheckbox = document.querySelector('#characters-use-web');
  const allCheckbox = document.querySelector('#characters-all');
  const articlesBox = document.querySelector('#characters-articles');

  function articleBoxes() {
    return [...document.querySelectorAll('.character-article')];
  }

  function syncAllCheckbox() {
    const boxes = articleBoxes();
    allCheckbox.checked = boxes.length > 0 && boxes.every(box => box.checked);
    allCheckbox.indeterminate = !allCheckbox.checked && boxes.some(box => box.checked);
  }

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
    document.querySelector('#character-age').value = character.age || '';
    document.querySelector('#character-gender').value = character.gender || '';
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
  allCheckbox.addEventListener('change', () => {
    for (const box of articleBoxes()) box.checked = allCheckbox.checked;
    allCheckbox.indeterminate = false;
  });
  articlesBox.addEventListener('change', event => {
    if (event.target.classList.contains('character-article')) syncAllCheckbox();
  });

  document.querySelector('#character-form').addEventListener('submit', async event => {
    event.preventDefault();
    const payload = {
      name: document.querySelector('#character-name').value.trim(),
      aliases: document.querySelector('#character-aliases').value.trim(),
      role: document.querySelector('#character-role').value.trim(),
      age: document.querySelector('#character-age').value.trim(),
      gender: document.querySelector('#character-gender').value.trim(),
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
    const articleIds = articleBoxes().filter(box => box.checked).map(box => Number(box.value));
    if (!articleIds.length) {
      notify(t('characters.noSelection'), true);
      return;
    }
    extractButton.disabled = true;
    try {
      const result = await api('/api/characters/extract-batch', {
        method: 'POST',
        body: JSON.stringify({ article_ids: articleIds }),
      });
      characters = (await api('/api/characters')).items || [];
      renderList();
      if (result.items?.length) loadCharacter(result.items[0]);
      notify(t('characters.batchDone', {
        articles: result.articles_total ?? articleIds.length,
        count: (result.items || []).length,
      }));
      const failed = (result.articles || []).filter(entry => entry.error);
      if (failed.length) {
        const details = failed.slice(0, 5).map(entry => `${entry.title}: ${entry.error}`).join('；');
        notify(t('characters.batchFailed', { count: failed.length, details }), true);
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
          if (selectedId !== null && (group.merge_ids || []).includes(selectedId)) {
            selectedId = group.keep_id;
          }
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

  renderList();
  return () => {};
}
