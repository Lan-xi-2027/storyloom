import { api } from '../api.js';
import { app, field, notify } from '../components.js';
import { setLanguage, t } from '../i18n.js';

export async function setupPage() {
  const settings = await api('/api/settings');
  const desktopDemo = settings.desktop ? `<button id="desktop-demo" type="button">${t('setup.tryDemo')}</button>` : '';
  app.innerHTML = `<div class="setup-shell"><section class="setup-intro"><span class="eyebrow">StoryLoom</span><h1>${t('setup.title')}</h1><p>${t('setup.subtitle')}</p><ol class="steps"><li class="active">1 · ${t('setup.stepLanguage')}</li><li>2 · ${t('setup.stepLLM')}</li><li>3 · ${t('setup.stepImage')}</li></ol><div class="desktop-demo">${desktopDemo}</div></section>
    <form id="setup-form" class="card setup-form"><h2>${t('setup.stepLanguage')}</h2>${field('common.language', `<select name="language"><option value="auto">${t('common.auto')}</option><option value="zh-CN">简体中文</option><option value="en-US">English</option></select>`)}
    <h2>${t('setup.stepLLM')}</h2><div class="form-grid">${field('setup.provider', '<select name="provider"><option value="openai_compatible">OpenAI compatible</option><option value="anthropic">Anthropic</option></select>')}${field('setup.preset', '<select name="preset"><option value="custom">Custom</option><option value="openai">OpenAI</option><option value="moonshot">Moonshot</option><option value="deepseek">DeepSeek</option><option value="openrouter">OpenRouter</option><option value="ollama">Ollama</option><option value="llamacpp">llama.cpp</option><option value="lmstudio">LM Studio</option></select>')}</div>
    ${field('setup.baseUrl', '<input name="base_url" type="url" placeholder="http://127.0.0.1:1234">')}${field('setup.chatPath', '<input name="chat_path" placeholder="/v1/chat/completions">')}${field('setup.model', '<input name="model" required>')}${field('setup.keyEnv', '<input name="api_key_env" value="STORYLOOM_LLM_API_KEY" pattern="[A-Za-z_][A-Za-z0-9_]*">')}<p class="muted">${t('setup.keyHelp')}</p>
    <h2>${t('setup.stepImage')}</h2>${field('settings.image', '<select name="image_provider"><option value="none">' + t('setup.skipImage') + '</option><option value="comfyui">ComfyUI</option><option value="a1111">A1111 / Forge / SD.Next</option><option value="openai">OpenAI-compatible image API</option></select>')}${field('settings.baseUrl', '<input name="image_base_url" type="text" placeholder="127.0.0.1:8188">')}${field('settings.imageWorkflow', '<input name="image_workflow" placeholder="presets/workflows/sdxl_txt2img.json (ComfyUI: API- or UI-format JSON)">')}${field('settings.imageModel', '<input name="image_model" placeholder="optional checkpoint / model override">')}
    <div class="actions"><button id="test-llm" type="button">${t('setup.test')}</button><button class="primary" type="submit">${t('setup.finish')}</button></div><p id="setup-result" role="status"></p></form></div>`;
  const form = document.querySelector('#setup-form');
  document.querySelector('#desktop-demo')?.addEventListener('click', async () => {
    await api('/api/setup/demo', { method: 'POST' });
    location.reload();
  });
  form.language.addEventListener('change', () => setLanguage(form.language.value));
  const payload = () => ({
    app: { language: form.language.value, data_dir: settings.config.app.data_dir },
    llm: { provider: form.provider.value, preset: form.preset.value, base_url: form.base_url.value, chat_path: form.chat_path.value, model: form.model.value, api_key_env: form.api_key_env.value },
    image: { provider: form.image_provider.value, base_url: form.image_base_url.value, workflow: form.image_workflow.value || 'presets/workflows/sdxl_txt2img.json', model: form.image_model.value },
    promptlab: {},
  });
  let tested = false;
  form.addEventListener('input', () => { tested = false; });
  document.querySelector('#test-llm').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    const result = document.querySelector('#setup-result'); result.textContent = t('setup.testing');
    try {
      await api('/api/setup/test/llm', { method: 'POST', body: JSON.stringify(payload()) });
      tested = true; result.textContent = t('connection.ok'); notify(t('connection.ok'));
    } catch (error) { result.textContent = error.message; notify(error.message, true); }
    finally { button.disabled = false; }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!tested) { notify(t('setup.testBeforeSave'), true); return; }
    try {
      const saved = await api('/api/setup', { method: 'POST', body: JSON.stringify(payload()) });
      if (saved.restart_required) {
        document.querySelector('#setup-result').textContent = t('setup.restartRequired');
        notify(t('setup.restartRequired'));
      } else location.reload();
    } catch (error) { notify(error.message, true); }
  });
}
