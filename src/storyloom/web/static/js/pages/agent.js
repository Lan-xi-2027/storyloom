import { api, streamAgent } from '../api.js';
import { app, escapeHtml, notify, renderSafeMarkdown } from '../components.js';
import { t } from '../i18n.js';

const TOOL_SUMMARY_LIMIT = 280;

export async function agentPage() {
  const [sessionData, articleData] = await Promise.all([
    api('/api/agent/sessions'),
    api('/api/articles'),
  ]);
  let sessions = Array.isArray(sessionData?.items) ? sessionData.items : [];
  const articles = Array.isArray(articleData?.items) ? articleData.items : [];
  let currentSessionId = null;
  let controller = null;
  let busy = false;
  let disposed = false;
  let assistant = null;
  const toolCards = new Map();

  const articleOptions = articles.map(article =>
    `<option value="${Number(article.id)}">${escapeHtml(article.title || '')}</option>`).join('');

  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('agent.title')}</h1><p>${t('agent.subtitle')}</p></div></div>
    <div class="agent-layout">
      <aside class="card agent-sessions-panel">
        <button id="agent-new" class="primary">${t('agent.newChat')}</button>
        <h2>${t('agent.sessions')}</h2>
        <div id="agent-sessions" class="agent-sessions"></div>
      </aside>
      <section class="card agent-chat">
        <div class="agent-toolbar">
          <label class="agent-article-field"><span>${t('agent.article')}</span>
            <select id="agent-article"><option value="">${t('agent.noArticle')}</option>${articleOptions}</select>
          </label>
        </div>
        <div id="agent-messages" class="agent-messages" aria-live="polite"></div>
        <div class="agent-composer">
          <textarea id="agent-input" rows="3" placeholder="${escapeHtml(t('agent.placeholder'))}" aria-label="${escapeHtml(t('agent.placeholder'))}"></textarea>
          <div class="actions"><button id="agent-send" class="primary">${t('agent.send')}</button><button id="agent-stop" disabled>${t('agent.stop')}</button></div>
        </div>
      </section>
    </div>`;

  const sessionsBox = document.querySelector('#agent-sessions');
  const messagesBox = document.querySelector('#agent-messages');
  const articleSelect = document.querySelector('#agent-article');
  const input = document.querySelector('#agent-input');
  const sendButton = document.querySelector('#agent-send');
  const stopButton = document.querySelector('#agent-stop');
  const newButton = document.querySelector('#agent-new');

  function renderSessions() {
    if (!sessions.length) {
      sessionsBox.innerHTML = `<p class="muted">${escapeHtml(t('agent.empty'))}</p>`;
      return;
    }
    sessionsBox.innerHTML = sessions.map(session => {
      const active = Number(session.id) === currentSessionId ? ' active' : '';
      const title = session.title
        ? escapeHtml(session.title)
        : escapeHtml(t('agent.untitled'));
      return `<div class="agent-session${active}" data-session-id="${Number(session.id)}">
          <button type="button" class="agent-session-open" data-open="${Number(session.id)}">${title}</button>
          <button type="button" class="danger agent-session-delete" data-delete="${Number(session.id)}" title="${escapeHtml(t('agent.deleteSession'))}" aria-label="${escapeHtml(t('agent.deleteSession'))}">×</button>
        </div>`;
    }).join('');
  }

  async function refreshSessions() {
    if (disposed) return;
    try {
      const data = await api('/api/agent/sessions');
      if (disposed) return;
      sessions = Array.isArray(data?.items) ? data.items : [];
      renderSessions();
    } catch (error) {
      notify(error.message, true);
    }
  }

  function showEmpty() {
    messagesBox.innerHTML = `
      <div class="agent-empty">
        <p class="agent-empty-title">${escapeHtml(t('agent.empty'))}</p>
        <p class="muted">${escapeHtml(t('agent.emptyHint'))}</p>
        <div class="agent-suggestions">
          <button type="button" class="agent-suggestion" data-suggest="agent.suggest1">${escapeHtml(t('agent.suggest1'))}</button>
          <button type="button" class="agent-suggestion" data-suggest="agent.suggest2">${escapeHtml(t('agent.suggest2'))}</button>
          <button type="button" class="agent-suggestion" data-suggest="agent.suggest3">${escapeHtml(t('agent.suggest3'))}</button>
        </div>
      </div>`;
  }

  function hideEmpty() {
    const empty = messagesBox.querySelector('.agent-empty');
    if (empty) empty.remove();
  }

  function scrollToBottom() {
    messagesBox.scrollTop = messagesBox.scrollHeight;
  }

  function appendUserMessage(content) {
    hideEmpty();
    const element = document.createElement('div');
    element.className = 'agent-message user';
    element.innerHTML = `<div class="agent-role">${escapeHtml(t('agent.you'))}</div><div class="agent-bubble">${escapeHtml(content)}</div>`;
    messagesBox.append(element);
    scrollToBottom();
  }

  function appendAssistantMessage(content) {
    hideEmpty();
    const element = document.createElement('div');
    element.className = 'agent-message assistant';
    element.innerHTML = `<div class="agent-role">${escapeHtml(t('agent.assistant'))}</div><div class="agent-bubble prose">${renderSafeMarkdown(content)}</div>`;
    messagesBox.append(element);
    scrollToBottom();
  }

  function appendError(message) {
    clearThinking();
    hideEmpty();
    const element = document.createElement('div');
    element.className = 'agent-message assistant agent-message-error';
    element.innerHTML = `<div class="agent-role">${escapeHtml(t('agent.assistant'))}</div><div class="agent-bubble error-text">${escapeHtml(message || t('agent.error'))}</div>`;
    messagesBox.append(element);
    scrollToBottom();
  }

  function showThinking() {
    hideEmpty();
    const element = document.createElement('div');
    element.className = 'agent-message assistant agent-thinking';
    element.innerHTML = `<div class="agent-role">${escapeHtml(t('agent.assistant'))}</div><div class="agent-bubble prose">${escapeHtml(t('agent.thinking'))}</div>`;
    messagesBox.append(element);
    scrollToBottom();
  }

  function clearThinking() {
    messagesBox.querySelectorAll('.agent-thinking').forEach(element => element.remove());
  }

  function ensureAssistant() {
    if (!assistant) {
      hideEmpty();
      const element = document.createElement('div');
      element.className = 'agent-message assistant';
      element.innerHTML = `<div class="agent-role">${escapeHtml(t('agent.assistant'))}</div><div class="agent-bubble prose"></div>`;
      messagesBox.append(element);
      assistant = { element, body: element.querySelector('.agent-bubble'), raw: '' };
    }
    return assistant;
  }

  function summarize(value) {
    let text;
    if (typeof value === 'string') {
      text = value;
    } else {
      try {
        text = JSON.stringify(value ?? {});
      } catch {
        text = String(value ?? '');
      }
    }
    return text.length > TOOL_SUMMARY_LIMIT ? `${text.slice(0, TOOL_SUMMARY_LIMIT)}…` : text;
  }

  function imagesMarkup(result) {
    const images = Array.isArray(result?.images) ? result.images : [];
    const items = images
      .filter(image =>
        image && image.image_id !== null && image.image_id !== undefined && image.image_id !== '')
      .map(image => ({
        id: Number(image?.image_id),
        alt: String(image?.path || t('agent.toolResult')),
      }))
      .filter(image => Number.isFinite(image.id));
    if (!items.length) return '';
    const markup = items.map(image =>
      `<img src="/api/images/${image.id}/file" loading="lazy" alt="${escapeHtml(image.alt)}">`).join('');
    return `<div class="agent-images">${markup}</div>`;
  }

  function createToolCard(id, name, args) {
    hideEmpty();
    const element = document.createElement('div');
    element.className = 'agent-tool';
    element.dataset.toolId = id === undefined || id === null ? '' : String(id);
    element.innerHTML = `<div class="agent-tool-head"><strong class="agent-tool-name">${escapeHtml(t('agent.toolCall', { name: name || '' }))}</strong><span class="agent-tool-status"></span></div>
      <div class="agent-tool-args"><span class="agent-tool-label">${escapeHtml(t('agent.toolArgs'))}</span><code>${escapeHtml(summarize(args ?? {}))}</code></div>
      <div class="agent-tool-result" hidden></div>`;
    messagesBox.append(element);
    if (element.dataset.toolId) toolCards.set(element.dataset.toolId, element);
    scrollToBottom();
    return element;
  }

  function updateToolCard(card, ok, result) {
    if (!card) return;
    card.classList.toggle('failed', !ok);
    const status = card.querySelector('.agent-tool-status');
    if (status) status.textContent = ok ? t('agent.toolDone') : t('agent.toolFailed');
    const resultBox = card.querySelector('.agent-tool-result');
    if (resultBox) {
      resultBox.hidden = false;
      resultBox.innerHTML = `<span class="agent-tool-label">${escapeHtml(t('agent.toolResult'))}</span><code>${escapeHtml(summarize(result ?? ''))}</code>${imagesMarkup(result)}`;
    }
    scrollToBottom();
  }

  function handleDelta(text) {
    if (!text) return;
    clearThinking();
    const target = ensureAssistant();
    target.raw += text;
    target.body.innerHTML = renderSafeMarkdown(target.raw);
    scrollToBottom();
  }

  function handleToolCall(data) {
    clearThinking();
    createToolCard(data?.id ?? '', data?.name || '', data?.arguments ?? {});
    assistant = null;
    scrollToBottom();
  }

  function handleToolResult(data) {
    clearThinking();
    const id = data?.id ?? '';
    const card = id === '' ? null : toolCards.get(String(id));
    const target = card || createToolCard(id, data?.name || '', {});
    updateToolCard(target, data?.ok !== false, data?.result);
  }

  function renderHistory(messages) {
    messagesBox.innerHTML = '';
    assistant = null;
    toolCards.clear();
    if (!Array.isArray(messages) || !messages.length) {
      showEmpty();
      return;
    }
    for (const message of messages) {
      if (message?.role === 'user') {
        appendUserMessage(message.content || '');
      } else if (message?.role === 'assistant') {
        if (message.content) appendAssistantMessage(message.content);
      } else if (message?.role === 'tool') {
        const card = createToolCard(
          message.tool_call_id || '',
          message.tool_name || '',
          message.tool_args ?? {},
        );
        updateToolCard(card, message.tool_ok !== false, message.tool_result ?? '');
      }
    }
    scrollToBottom();
  }

  async function openSession(sessionId) {
    if (busy || disposed || !Number.isFinite(sessionId)) return;
    try {
      const session = await api(`/api/agent/sessions/${sessionId}`);
      currentSessionId = Number(session.id);
      renderSessions();
      renderHistory(session.messages || []);
      const articleId = session.article_id === null || session.article_id === undefined
        ? ''
        : String(session.article_id);
      const known = [...articleSelect.options].some(option => option.value === articleId);
      articleSelect.value = articleId && known ? articleId : '';
    } catch (error) {
      notify(error.message, true);
    }
  }

  function resetConversation(resetArticle) {
    currentSessionId = null;
    assistant = null;
    toolCards.clear();
    if (resetArticle) articleSelect.value = '';
    renderSessions();
    showEmpty();
    input.focus();
  }

  async function removeSession(sessionId, button) {
    if (!confirm(t('agent.deleteConfirm'))) return;
    button.disabled = true;
    try {
      await api(`/api/agent/sessions/${sessionId}`, { method: 'DELETE' });
      if (currentSessionId === sessionId) resetConversation(true);
      await refreshSessions();
    } catch (error) {
      button.disabled = false;
      notify(error.message, true);
    }
  }

  function setBusy(value) {
    busy = value;
    sendButton.disabled = value;
    stopButton.disabled = !value;
    input.disabled = value;
    newButton.disabled = value;
    articleSelect.disabled = value;
  }

  function finishRound(roundController) {
    if (controller !== roundController) return;
    controller = null;
    assistant = null;
    clearThinking();
    setBusy(false);
    refreshSessions();
  }

  async function sendMessage() {
    if (busy || disposed) return;
    const content = input.value.trim();
    if (!content) return;
    const articleId = articleSelect.value === '' ? null : Number(articleSelect.value);
    const roundController = new AbortController();
    controller = roundController;
    toolCards.clear();
    assistant = null;
    setBusy(true);
    input.value = '';
    appendUserMessage(content);
    showThinking();
    try {
      let sessionId = currentSessionId;
      if (sessionId === null) {
        const created = await api('/api/agent/sessions', {
          method: 'POST',
          body: JSON.stringify({ title: content.slice(0, 40), article_id: articleId }),
        });
        sessionId = Number(created.id);
        currentSessionId = sessionId;
        await refreshSessions();
      }
      await streamAgent(sessionId, { content, article_id: articleId }, {
        signal: roundController.signal,
        onDelta: handleDelta,
        onToolCall: handleToolCall,
        onToolResult: handleToolResult,
        onDone: () => finishRound(roundController),
        onCancelled: () => {
          if (!disposed) notify(t('agent.cancelled'));
          finishRound(roundController);
        },
        onError: data => {
          const message = data?.message || t('agent.error');
          if (!disposed) {
            notify(message, true);
            appendError(message);
          }
          finishRound(roundController);
        },
      });
    } catch (error) {
      if (disposed) return;
      if (error.name === 'AbortError') {
        notify(t('agent.cancelled'));
      } else {
        notify(error.message, true);
        appendError(error.message);
      }
    } finally {
      if (!disposed) finishRound(roundController);
    }
  }

  newButton.addEventListener('click', () => {
    if (busy) return;
    resetConversation(false);
  });
  sendButton.addEventListener('click', sendMessage);
  stopButton.addEventListener('click', () => controller?.abort());
  sessionsBox.addEventListener('click', async event => {
    if (busy) return;
    const deleteButton = event.target.closest('[data-delete]');
    if (deleteButton) {
      const sessionId = Number(deleteButton.dataset.delete);
      if (Number.isFinite(sessionId)) await removeSession(sessionId, deleteButton);
      return;
    }
    const openButton = event.target.closest('[data-open]');
    if (!openButton) return;
    const sessionId = Number(openButton.dataset.open);
    if (Number.isFinite(sessionId)) await openSession(sessionId);
  });
  messagesBox.addEventListener('click', event => {
    const suggestion = event.target.closest('[data-suggest]');
    if (!suggestion || busy) return;
    input.value = t(suggestion.dataset.suggest);
    input.focus();
  });

  renderSessions();
  showEmpty();
  return () => {
    disposed = true;
    controller?.abort();
  };
}
