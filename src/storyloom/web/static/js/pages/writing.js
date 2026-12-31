import { api, streamWriting } from '../api.js';
import { app, errorMessage, escapeHtml, field, notify } from '../components.js';
import { t } from '../i18n.js';

export async function writingPage() {
  const { items: characters = [] } = await api('/api/characters');
  const picker = characters.length
    ? characters.map(character => `<label class="check"><input type="checkbox" name="writing-character" value="${character.id}"><span>${escapeHtml(character.name)}${character.role ? ` · ${escapeHtml(character.role)}` : ''}</span></label>`).join('')
    : `<p class="muted">${t('characters.empty')}</p>`;
  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('writing.title')}</h1><p>${t('writing.subtitle')}</p></div></div>
    <div class="writing-layout"><section class="card">
      ${field('writing.mode', '<select id="writing-mode"><option value="continue">' + t('writing.continue') + '</option><option value="rewrite">' + t('writing.rewrite') + '</option></select>')}
      ${field('articles.source', '<textarea id="writing-source" placeholder="' + t('articles.source') + '"></textarea>')}
      ${field('writing.instruction', '<input id="writing-instruction" placeholder="' + t('common.optional') + '">')}
      <div class="character-picker"><h3>${t('writing.characters')}</h3><div class="character-options">${picker}</div><p class="muted">${t('writing.characterHint')}</p></div>
      <div class="actions"><button id="writing-generate" class="primary">${t('writing.generate')}</button><button id="writing-stop" disabled>${t('writing.stop')}</button></div>
    </section><section class="card output-card"><h2>${t('writing.output')}</h2><div id="writing-output" class="prose output" aria-live="polite">${t('writing.empty')}</div></section></div>`;
  const generate = document.querySelector('#writing-generate');
  const stop = document.querySelector('#writing-stop');
  const output = document.querySelector('#writing-output');
  let controller;
  generate.addEventListener('click', async () => {
    controller = new AbortController();
    generate.disabled = true; stop.disabled = false; output.textContent = '';
    const characterIds = [...document.querySelectorAll('input[name="writing-character"]:checked')]
      .map(input => Number(input.value));
    try {
      await streamWriting({
        mode: document.querySelector('#writing-mode').value,
        text: document.querySelector('#writing-source').value,
        instruction: document.querySelector('#writing-instruction').value,
        character_ids: characterIds,
      }, {
        signal: controller.signal,
        onDelta: text => { output.textContent += text; },
        onError: data => notify(data.message || errorMessage(data), true),
      });
    } catch (error) {
      if (error.name === 'AbortError') notify(t('writing.cancelled'));
      else notify(error.message, true);
    } finally {
      generate.disabled = false; stop.disabled = true;
    }
  });
  stop.addEventListener('click', () => controller?.abort());
  return () => controller?.abort();
}
