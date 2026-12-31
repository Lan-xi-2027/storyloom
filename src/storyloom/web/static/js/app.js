import { api } from './api.js';
import { app, escapeHtml } from './components.js';
import { configureI18n, t } from './i18n.js';
import { notFound, renderRoute, route, startRouter } from './router.js';
import { agentPage } from './pages/agent.js';
import { articlesPage, editArticle } from './pages/articles.js';
import { charactersPage } from './pages/characters.js';
import { imagesPage } from './pages/images.js';
import { promptlabPage } from './pages/promptlab.js';
import { relationsPage } from './pages/relations.js';
import { settingsPage } from './pages/settings.js';
import { setupPage } from './pages/setup.js';
import { writingPage } from './pages/writing.js';

async function bootstrap() {
  try {
    const status = await api('/api/setup/status');
    const settings = await api('/api/settings');
    const preference = localStorage.getItem('storyloom.language') || settings.config.app.language;
    configureI18n(settings.translations, preference);
    document.querySelector('#demo-badge').hidden = !status.demo;
    if (!status.configured) {
      document.querySelector('#navigation').hidden = true;
      document.addEventListener('storyloom:language', setupPage);
      await setupPage();
      return;
    }
    renderNavigation();
    route('articles', articlesPage);
    route('editor', editArticle);
    route('writing', writingPage);
    route('agent', agentPage);
    route('characters', charactersPage);
    route('relations', relationsPage);
    route('promptlab', promptlabPage);
    route('images', imagesPage);
    route('settings', settingsPage);
    notFound(articlesPage);
    document.addEventListener('storyloom:language', renderNavigation);
    document.addEventListener('storyloom:rerender', renderRoute);
    await startRouter();
  } catch (error) {
    app.innerHTML = `<div class="card error-text" role="alert">${escapeHtml(error.message)}</div>`;
  }
}

function renderNavigation() {
  const navigation = document.querySelector('#navigation');
  navigation.hidden = false;
  navigation.innerHTML = [
    ['articles', 'nav.articles'], ['writing', 'nav.writing'], ['agent', 'nav.agent'],
    ['characters', 'nav.characters'], ['relations', 'nav.relations'],
    ['promptlab', 'nav.promptlab'], ['images', 'nav.images'], ['settings', 'nav.settings'],
  ].map(([path, key]) => `<a href="#${path}">${t(key)}</a>`).join('');
}

bootstrap();
