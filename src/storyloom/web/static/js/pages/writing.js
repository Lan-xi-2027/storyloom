import { streamWriting } from '../api.js';
import { app, errorMessage, field, notify } from '../components.js';
import { t } from '../i18n.js';

export async function writingPage() {
  app.innerHTML = `
    <div class="page-heading"><div><h1>${t('writing.title')}</h1><p>${t('writing.subtitle')}</p></div></div>
    <div class="writing-layout"><section class="card">
      ${field('writing.mode', '<select id="writing-mode"><option value="continue">' + t('writing.continue') + '</option><option value="rewrite">' + t('writing.rewrite') + '</option></select>')}
      ${field('articles.source', '<textarea id="writing-source" placeholder="' + t('articles.source') + '"></textarea>')}
      ${field('writing.instruction', '<input id="writing-instruction" placeholder="' + t('common.optional') + '">')}
      <div class="actions"><button id="writing-generate" class="primary">${t('writing.generate')}</button><button id="writing-stop" disabled>${t('writing.stop')}</button></div>
    </section><section class="card output-card"><h2>${t('writing.output')}</h2><div id="writing-output" class="prose output" aria-live="polite">${t('writing.empty')}</div></section></div>`;
  const generate = document.querySelector('#writing-generate');
  const stop = document.querySelector('#writing-stop');
  const output = document.querySelector('#writing-output');
  let controller;
  generate.addEventListener('click', async () => {
    controller = new AbortController();
    generate.disabled = true; stop.disabled = false; output.textContent = '';
    try {
      await streamWriting({
        mode: document.querySelector('#writing-mode').value,
        text: document.querySelector('#writing-source').value,
        instruction: document.querySelector('#writing-instruction').value,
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
