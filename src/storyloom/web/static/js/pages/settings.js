import { api } from '../api.js';
import { app, download, escapeHtml, field, notify } from '../components.js';
import { setLanguage, t } from '../i18n.js';

export async function settingsPage() {
  const data = await api('/api/settings');
  const config = data.config;
  app.innerHTML = `<div class="page-heading"><div><h1>${t('settings.title')}</h1><p>${t('settings.subtitle')}</p></div></div>
    ${config.app.non_loopback_warning ? `<div class="banner warning">${t('network.warning')}</div>` : ''}
    <section class="card"><h2>${t('common.language')}</h2>${field('common.language', `<select id="interface-language"><option value="auto">${t('common.auto')}</option><option value="zh-CN">简体中文</option><option value="en-US">English</option></select>`)}<p class="muted">${t('app.demo')}: ${data.demo ? t('settings.yes') : t('settings.no')}</p></section>
    <div class="settings-grid"><section class="card"><h2>${t('settings.llm')}</h2><dl class="config-list"><div><dt>${t('settings.provider')}</dt><dd>${escapeHtml(config.llm.provider)} / ${escapeHtml(config.llm.preset)}</dd></div><div><dt>${t('settings.baseUrl')}</dt><dd>${escapeHtml(config.llm.base_url || config.llm.preset)}</dd></div><div><dt>${t('settings.model')}</dt><dd>${escapeHtml(config.llm.model || '—')}</dd></div><div><dt>${t('settings.keyConfigured')}</dt><dd>${config.llm.api_key_configured ? t('settings.yes') : t('settings.no')}</dd></div></dl><p class="muted">config.toml · ${escapeHtml(config.llm.api_key_env)}</p></section>
    <section class="card"><h2>${t('settings.image')}</h2><dl class="config-list"><div><dt>${t('settings.provider')}</dt><dd>${escapeHtml(config.image.provider)}</dd></div><div><dt>${t('settings.baseUrl')}</dt><dd>${escapeHtml(config.image.base_url || '—')}</dd></div><div><dt>${t('settings.imageWorkflow')}</dt><dd>${escapeHtml(config.image.workflow || '—')}</dd></div><div><dt>${t('settings.imageModel')}</dt><dd>${escapeHtml(config.image.model || 'auto')}</dd></div></dl></section></div>
    <section class="card"><h2>${t('settings.backup')}</h2><p>${t('settings.restoreWarning')}</p><div class="actions"><button id="export-backup">${t('settings.exportBackup')}</button><label class="button file-button">${t('settings.restoreBackup')}<input id="restore-backup" type="file" accept=".zip" hidden></label></div></section>`;
  const languageSelect = document.querySelector('#interface-language');
  languageSelect.value = localStorage.getItem('storyloom.language') || config.app.language;
  languageSelect.addEventListener('change', () => {
    localStorage.setItem('storyloom.language', languageSelect.value);
    setLanguage(languageSelect.value);
    document.dispatchEvent(new CustomEvent('storyloom:rerender'));
  });
  document.querySelector('#export-backup').addEventListener('click', () => download('/api/backup/export'));
  document.querySelector('#restore-backup').addEventListener('change', async event => {
    const file = event.target.files[0];
    if (!file || !confirm(t('settings.restoreWarning'))) return;
    const form = new FormData(); form.append('file', file);
    try { await api('/api/backup/restore', { method: 'POST', body: form }); notify(t('settings.restoreSuccess')); }
    catch (error) { notify(error.message, true); }
  });
}
