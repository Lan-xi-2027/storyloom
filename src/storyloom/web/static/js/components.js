import { t } from './i18n.js';

export const app = document.querySelector('#app');
export const toast = document.querySelector('#toast');
let toastTimer;

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]);
}

export function notify(message, isError = false) {
  clearTimeout(toastTimer);
  toast.textContent = message;
  toast.classList.toggle('error', isError);
  toastTimer = setTimeout(() => { toast.textContent = ''; }, 6000);
}

export function errorMessage(error) {
  const detail = error?.detail;
  if (detail?.kind) return t(`provider.${detail.kind}`, { status: detail.status ?? '' });
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(item => `${item.loc?.join('.')}: ${item.msg}`).join('; ');
  return error?.message || t('common.error');
}

export function field(labelKey, control) {
  return `<label><span>${escapeHtml(t(labelKey))}</span>${control}</label>`;
}

export function emptyState(messageKey) {
  return `<div class="empty"><p>${escapeHtml(t(messageKey))}</p></div>`;
}

export function icon(name) {
  const paths = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    upload: '<path d="M12 16V4m-5 5 5-5 5 5M5 15v5h14v-5"/>',
    download: '<path d="M12 4v12m-5-5 5 5 5-5M5 20h14"/>',
    copy: '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5H5v11h3"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m4 17 5-5 4 4 3-3 5 5"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
  };
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths[name] || paths.plus}</svg>`;
}

export async function copyText(text) {
  await navigator.clipboard.writeText(text);
  notify(t('common.copied'));
}

export function download(url) {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = '';
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
}

export function renderSafeMarkdown(source) {
  const escaped = escapeHtml(source);
  const lines = escaped.split('\n');
  let html = '';
  let inParagraph = false;
  for (const line of lines) {
    const heading = /^(#{1,3})\s+(.+)$/.exec(line);
    if (heading) {
      if (inParagraph) { html += '</p>'; inParagraph = false; }
      const level = heading[1].length + 1;
      html += `<h${level}>${inlineMarkdown(heading[2])}</h${level}>`;
    } else if (!line.trim()) {
      if (inParagraph) { html += '</p>'; inParagraph = false; }
    } else {
      if (!inParagraph) { html += '<p>'; inParagraph = true; } else html += '<br>';
      html += inlineMarkdown(line);
    }
  }
  if (inParagraph) html += '</p>';
  return html;
}

function inlineMarkdown(text) {
  return text
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*]+)\*/g, '<em>$1</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
}
