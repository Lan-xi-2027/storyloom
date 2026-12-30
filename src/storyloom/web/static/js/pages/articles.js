import { api } from '../api.js';
import { app, emptyState, escapeHtml, icon, notify, renderSafeMarkdown } from '../components.js';
import { t } from '../i18n.js';

export async function articlesPage() {
  const data = await api('/api/articles');
  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('articles.title')}</h1><p>${t('articles.subtitle')}</p></div>
      <div class="actions"><button id="new-article" class="primary">${icon('plus')}${t('articles.new')}</button>
      <label class="button file-button">${icon('upload')}${t('articles.import')}<input id="import-article" type="file" accept=".md,.txt,.docx" hidden></label></div></div>
    <div class="toolbar"><input id="article-search" type="search" placeholder="${t('common.search')}" aria-label="${t('common.search')}"></div>
    <section id="article-list" class="article-grid">${renderList(data.items)}</section>`;
  document.querySelector('#new-article').addEventListener('click', () => editArticle());
  document.querySelector('#article-search').addEventListener('input', debounce(async event => {
    const result = await api(`/api/articles?q=${encodeURIComponent(event.target.value)}`);
    document.querySelector('#article-list').innerHTML = renderList(result.items);
  }, 200));
  document.querySelector('#import-article').addEventListener('change', async event => {
    const file = event.target.files[0];
    if (!file) return;
    const form = new FormData(); form.append('file', file);
    try {
      const article = await api('/api/articles/import', { method: 'POST', body: form });
      location.hash = `editor/${article.id}`;
    } catch (error) { notify(error.message, true); }
  });
}

function renderList(items) {
  if (!items.length) return emptyState('articles.empty');
  return items.map(item => `<a class="article-card" href="#editor/${item.id}">
    <div class="article-meta">${t('articles.updated')} ${escapeHtml(formatDate(item.updated_at))}</div>
    <h2>${escapeHtml(item.title)}</h2><p>${escapeHtml(item.excerpt)}</p><span>${t('articles.read')} →</span></a>`).join('');
}

async function editArticle(articleId = null) {
  const article = articleId ? await api(`/api/articles/${articleId}`) : { title: '', content: '', chapters: [] };
  app.innerHTML = `
    <div class="page-heading"><div><a href="#articles" class="back">← ${t('common.back')}</a><h1>${articleId ? t('common.edit') : t('articles.new')}</h1></div>
      ${articleId ? `<button id="delete-article" class="danger">${t('common.delete')}</button>` : ''}</div>
    <form id="article-form" class="editor-layout">
      <div class="editor-main card"><label><span>${t('articles.untitled')}</span><input id="article-title" required maxlength="300" value="${escapeHtml(article.title)}" placeholder="${t('articles.untitled')}"></label>
      <label><span>${t('articles.content')}</span><textarea id="article-content" class="article-editor">${escapeHtml(article.content)}</textarea></label>
      <div class="actions"><button class="primary" type="submit">${t('common.save')}</button><button type="button" id="preview-toggle">${t('articles.read')}</button></div></div>
      <aside class="card chapter-panel"><h2>${t('articles.chapters')}</h2><div id="chapters">${(article.chapters || []).map(chapter => `<details data-chapter="${chapter.id}"><summary>${escapeHtml(chapter.title)}</summary><textarea>${escapeHtml(chapter.content)}</textarea><button type="button" class="save-chapter">${t('common.save')}</button></details>`).join('')}</div>
      ${articleId ? `<input id="chapter-title" placeholder="${t('articles.chapterTitle')}"><button id="add-chapter" type="button">${t('articles.addChapter')}</button>` : ''}</aside>
    </form><article id="article-preview" class="card prose" hidden></article>`;
  let currentId = articleId;
  document.querySelector('#article-form').addEventListener('submit', async event => {
    event.preventDefault();
    const payload = { title: document.querySelector('#article-title').value, content: document.querySelector('#article-content').value };
    try {
      const saved = await api(currentId ? `/api/articles/${currentId}` : '/api/articles', { method: currentId ? 'PATCH' : 'POST', body: JSON.stringify(payload) });
      currentId = saved.id; notify(t('articles.saveSuccess'));
      if (!articleId) location.hash = `editor/${currentId}`;
    } catch (error) { notify(error.message, true); }
  });
  document.querySelector('#preview-toggle').addEventListener('click', () => {
    const preview = document.querySelector('#article-preview');
    preview.hidden = !preview.hidden;
    preview.innerHTML = renderSafeMarkdown(document.querySelector('#article-content').value);
  });
  document.querySelector('#add-chapter')?.addEventListener('click', async () => {
    const input = document.querySelector('#chapter-title');
    if (!input.value.trim()) return;
    await api(`/api/articles/${currentId}/chapters`, { method: 'POST', body: JSON.stringify({ title: input.value, content: '' }) });
    editArticle(currentId);
  });
  document.querySelectorAll('.save-chapter').forEach(button => button.addEventListener('click', async () => {
    const details = button.closest('details');
    await api(`/api/articles/chapters/${details.dataset.chapter}`, { method: 'PATCH', body: JSON.stringify({ content: details.querySelector('textarea').value }) });
    notify(t('common.saved'));
  }));
  document.querySelector('#delete-article')?.addEventListener('click', async () => {
    if (!confirm(t('common.confirmDelete'))) return;
    await api(`/api/articles/${currentId}`, { method: 'DELETE' });
    location.hash = 'articles';
  });
}

export { editArticle };

function formatDate(value) {
  try { return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value)); }
  catch { return value; }
}

function debounce(callback, delay) {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => callback(...args), delay); };
}
