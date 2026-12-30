import { api } from '../api.js';
import { app, emptyState, escapeHtml, notify } from '../components.js';
import { t } from '../i18n.js';

export async function imagesPage() {
  const data = await api('/api/images');
  app.innerHTML = `<div class="page-heading"><div><h1>${t('images.title')}</h1><p>${t('images.subtitle')}</p></div></div>
    <section class="image-grid">${data.items.length ? data.items.map(imageCard).join('') : emptyState('images.empty')}</section>`;
  app.querySelectorAll('.retry-image').forEach(button => button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await api(`/api/images/${button.dataset.image}/retry`, { method: 'POST' });
      notify(t('images.jobQueued')); setTimeout(imagesPage, 600);
    } catch (error) { notify(error.message, true); button.disabled = false; }
  }));
}

function imageCard(image) {
  const status = image.status === 'completed' ? t('images.completed') : image.status === 'failed' ? t('images.failed') : t('images.pending');
  return `<article class="card image-card">${image.status === 'completed' && image.path ? `<a href="/api/images/${image.id}/file" target="_blank" rel="noopener"><img src="/api/images/${image.id}/file" alt="StoryLoom generated scene" loading="lazy"></a>` : `<div class="image-placeholder">${status}</div>`}
    <div class="image-info"><span class="badge ${image.status}">${status}</span><dl><div><dt>${t('images.seed')}</dt><dd>${escapeHtml(image.seed ?? '—')}</dd></div><div><dt>${t('images.backend')}</dt><dd>${escapeHtml(image.backend)}</dd></div><div><dt>${t('images.duration')}</dt><dd>${image.duration_ms == null ? '—' : `${image.duration_ms} ms`}</dd></div></dl>
    ${image.error ? `<p class="error-text">${escapeHtml(image.error)}</p>` : ''}
    ${image.status === 'failed' && image.prompt_item_id ? `<button class="retry-image" data-image="${image.id}">${t('common.retry')}</button>` : ''}</div></article>`;
}
