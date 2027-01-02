/* StoryLoom 手机版 —— 核心：DOM 工具、API/SSE、路由、弹层、富文本渲染、自动保存。
   纯原生 ES 模块，无构建链、无外部资源。 */

export const TOKEN_KEY = 'storyloom.mobile.token';

export const state = {
  token: '',
  info: null,
  view: 'library',
  params: {},
  renderSeq: 0,
  online: true,
  activeAutosave: null,
  beforeUnloadGuard: null,
  viewCleanup: null,
  viewRefresh: null,
  flushPromise: null,
  authMessage: '',
  pingInfo: null,
  dirtyDomains: new Set(),
};

export const VIEWS = {};
export const VIEW_META = {};
const ROOT_TABS = new Set(['library', 'writing', 'agent', 'characters', 'more']);

export function registerView(name, meta, fn) {
  VIEW_META[name] = meta || {};
  VIEWS[name] = fn;
}

/* ------------------------------------------------------------------ DOM */
export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function append(node, children) {
  for (const child of children) {
    if (child === null || child === undefined || child === false || child === true) continue;
    if (Array.isArray(child)) { append(node, child); continue; }
    if (child instanceof Node) { node.appendChild(child); continue; }
    node.appendChild(document.createTextNode(String(child)));
  }
  return node;
}

export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  if (props) {
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === 'class') { node.className = value; continue; }
      if (key === 'text') { node.textContent = value; continue; }
      if (key === 'style' && typeof value === 'object') { Object.assign(node.style, value); continue; }
      if (key === 'dataset') { Object.assign(node.dataset, value); continue; }
      if (key.startsWith('on') && typeof value === 'function') {
        node.addEventListener(key.slice(2).toLowerCase(), value);
        continue;
      }
      if (key === 'for') { node.setAttribute('for', value); continue; }
      if (key in node && typeof value !== 'string') {
        try { node[key] = value; continue; } catch (err) { /* fall through */ }
      }
      if (value === true) { node.setAttribute(key, ''); continue; }
      node.setAttribute(key, String(value));
    }
  }
  append(node, children);
  if (tag === 'select' && props && 'value' in props && props.value !== undefined && props.value !== null) {
    node.value = String(props.value);
  }
  return node;
}

export function option(value, label, selected) {
  return h('option', { value: String(value), selected: !!selected }, label);
}

export function segmented(options, initial, onChange) {
  const wrap = h('div', { class: 'segmented' });
  const buttons = new Map();
  let current = initial;
  for (const [value, label] of options) {
    const button = h('button', { type: 'button', class: value === current ? 'active' : '' }, label);
    button.addEventListener('click', () => {
      if (current === value) return;
      current = value;
      for (const [v, btn] of buttons) btn.classList.toggle('active', v === value);
      onChange(value);
    });
    buttons.set(value, button);
    wrap.appendChild(button);
  }
  return wrap;
}

/* --------------------------------------------------------------- 格式化 */
export function formatTime(value) {
  if (!value) return '';
  const text = String(value);
  let date = new Date(text);
  if (isNaN(date.getTime())) {
    const fixed = text.includes('T') || text.includes(' ') ? text.replace(' ', 'T') + 'Z' : text;
    date = new Date(fixed);
  }
  if (isNaN(date.getTime())) return text;
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const hm = pad(date.getHours()) + ':' + pad(date.getMinutes());
  const sameDay = date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth() && date.getDate() === now.getDate();
  if (sameDay) return '今天 ' + hm;
  const md = pad(date.getMonth() + 1) + '-' + pad(date.getDate()) + ' ' + hm;
  if (date.getFullYear() === now.getFullYear()) return md;
  return date.getFullYear() + '-' + md;
}

export function truncate(text, limit = 80) {
  const value = String(text || '');
  return value.length > limit ? value.slice(0, limit) + '…' : value;
}

export function prettyJson(value, limit = 3200) {
  let text;
  if (typeof value === 'string') text = value;
  else {
    try { text = JSON.stringify(value, null, 2); } catch (err) { text = String(value); }
    if (text === undefined) text = String(value);
  }
  return text.length > limit ? text.slice(0, limit) + '\n…（内容已截断）' : text;
}

/* ------------------------------------------------------------------ toast */
let toastTimer = null;
export function toast(message, kind = '') {
  const node = document.getElementById('toast');
  if (!node) return;
  node.textContent = String(message === undefined || message === null ? '' : message);
  node.className = 'show' + (kind ? ' ' + kind : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.className = kind || ''; }, kind === 'error' ? 4600 : 2600);
}

/* --------------------------------------------------------------- 网络状态 */
export function setOnline(online) {
  state.online = !!online;
  const chip = document.getElementById('conn');
  const text = document.getElementById('conn-text');
  if (chip) chip.classList.toggle('offline', !online);
  if (text) text.textContent = online ? '已连接' : '已断开';
}

export async function ping() {
  try {
    const res = await fetch('/api/mobile/ping', { cache: 'no-store' });
    if (!res.ok) throw new Error('bad status');
    const data = await res.json();
    state.pingInfo = data;
    setOnline(true);
  } catch (err) {
    setOnline(false);
  }
}

/* ------------------------------------------------------------------ API */
export class ApiError extends Error {
  constructor(status, message, data) {
    super(message || '请求失败');
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (state.token) headers['X-StoryLoom-Token'] = state.token;
  return headers;
}

async function extractError(res) {
  try {
    const data = await res.json();
    if (data && typeof data.detail === 'string') return data.detail;
    if (data && data.detail !== undefined && data.detail !== null) {
      return typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    }
  } catch (err) { /* not json */ }
  try {
    const text = await res.text();
    if (text) return text.slice(0, 300);
  } catch (err) { /* ignore */ }
  return '请求失败（HTTP ' + res.status + '）';
}

export async function rawFetch(path, options = {}) {
  const { method = 'GET', body, formData, signal } = options;
  const headers = authHeaders({});
  let payload;
  if (formData) payload = formData;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload, signal, cache: 'no-store' });
  } catch (err) {
    if (err && err.name === 'AbortError') throw err;
    setOnline(false);
    throw new ApiError(0, '无法连接到电脑端 StoryLoom。请确认电脑端已开启「手机同步」，并且手机与电脑在同一个 Wi-Fi / 局域网内。');
  }
  setOnline(true);
  if (res.status === 401) {
    handleUnauthorized();
    throw new ApiError(401, '配对令牌已失效，请重新配对。');
  }
  if (!res.ok) throw new ApiError(res.status, await extractError(res));
  return res;
}

export async function api(path, options = {}) {
  const res = await rawFetch(path, options);
  if (res.status === 204) return null;
  const type = res.headers.get('content-type') || '';
  if (type.includes('application/json')) return res.json();
  return res.text();
}

export async function apiText(path, options = {}) {
  const res = await rawFetch(path, options);
  return res.text();
}

export async function apiBlob(path, options = {}) {
  const res = await rawFetch(path, options);
  return res.blob();
}

/* SSE：event: xxx / data: {...} */
export async function streamSSE(path, options, onEvent) {
  const res = await rawFetch(path, Object.assign({ method: 'POST' }, options || {}));
  if (!res.body) throw new ApiError(500, '浏览器不支持流式响应。');
  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index;
    while ((index = buffer.indexOf('\n\n')) >= 0) {
      const chunk = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      let event = 'message';
      const dataLines = [];
      for (const rawLine of chunk.split('\n')) {
        const line = rawLine.replace(/\r$/, '');
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      }
      let data = {};
      if (dataLines.length) {
        try { data = JSON.parse(dataLines.join('\n')); } catch (err) { data = {}; }
      }
      onEvent(event, data);
    }
  }
  if (buffer.trim()) {
    let event = 'message';
    const dataLines = [];
    for (const rawLine of buffer.split('\n')) {
      const line = rawLine.replace(/\r$/, '');
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    let data = {};
    if (dataLines.length) {
      try { data = JSON.parse(dataLines.join('\n')); } catch (err) { data = {}; }
    }
    onEvent(event, data);
  }
}

/* ---------------------------------------------------------------- 信息缓存 */
let infoPending = null;
export async function loadInfo(force = false) {
  if (state.info && !force) return state.info;
  if (!infoPending || force) {
    infoPending = api('/api/mobile/info')
      .then((info) => { state.info = info; return info; })
      .finally(() => { infoPending = null; });
  }
  return infoPending;
}

/* ------------------------------------------------------------------ 路由 */
function currentEntry() {
  const value = history.state;
  if (value && typeof value === 'object' && typeof value.view === 'string' && VIEWS[value.view]) return value;
  return { view: 'library', params: {}, depth: 0 };
}

export function go(viewName, params = {}, options = {}) {
  flushBeforeLeave();
  const current = history.state && typeof history.state === 'object' ? history.state : {};
  const depth = options.replace ? (current.depth || 0) : ((current.depth || 0) + 1);
  const entry = { view: viewName, params: params || {}, depth };
  if (options.replace) history.replaceState(entry, '');
  else history.pushState(entry, '');
  render();
}

export function goBack(fallback = 'library') {
  flushBeforeLeave();
  const current = history.state && typeof history.state === 'object' ? history.state : {};
  if ((current.depth || 0) > 0) { history.back(); return; }
  go(fallback, {}, { replace: true });
}

export function replaceRoute(viewName, params = {}) {
  go(viewName, params, { replace: true });
}

export function updateRouteParams(params = {}) {
  const current = history.state && typeof history.state === 'object' ? history.state : {};
  history.replaceState({ view: current.view || state.view, params, depth: current.depth || 0 }, '');
}

export function cleanupView() {
  const cleanup = state.viewCleanup;
  state.viewCleanup = null;
  state.viewRefresh = null;
  state.activeAutosave = null;
  state.beforeUnloadGuard = null;
  if (typeof cleanup === 'function') {
    try { cleanup(); } catch (err) { /* 清理失败不影响导航 */ }
  }
}

export function flushBeforeLeave() {
  const editor = state.activeAutosave;
  if (!editor) return;
  try {
    const pending = editor.flush();
    state.flushPromise = pending && typeof pending.then === 'function' ? pending.catch(() => {}) : null;
  } catch (err) { /* ignore */ }
}

export async function flushBeforeLeaveAsync() {
  flushBeforeLeave();
  if (state.flushPromise) await state.flushPromise;
}

function handleUnauthorized() {
  if (state.view === 'pairing') return;
  state.authMessage = '配对令牌已失效，请在电脑端「手机同步」页面重新扫码，或输入新的配对令牌。';
  state.info = null;
  cleanupView();
  history.replaceState({ view: 'pairing', params: {}, depth: 0 }, '');
  render();
}

export async function render() {
  const entry = currentEntry();
  let viewName = entry.view;
  if (!state.token && viewName !== 'pairing') {
    history.replaceState({ view: 'pairing', params: {}, depth: 0 }, '');
    viewName = 'pairing';
  }
  const params = entry.params || {};
  state.view = viewName;
  state.params = params;
  const seq = ++state.renderSeq;
  cleanupView();
  const meta = VIEW_META[viewName] || {};
  const view = document.getElementById('view');
  if (!view) return;
  clear(view);
  const titleEl = document.getElementById('tb-title');
  if (titleEl) titleEl.textContent = typeof meta.title === 'function' ? meta.title(params) : (meta.title || 'StoryLoom');
  const back = document.getElementById('tb-back');
  if (back) back.hidden = ROOT_TABS.has(viewName) || viewName === 'pairing';
  const tabbar = document.getElementById('tabbar');
  if (tabbar) tabbar.hidden = viewName === 'pairing';
  const refreshBtn = document.getElementById('tb-refresh');
  if (refreshBtn) refreshBtn.hidden = viewName === 'pairing';
  const conn = document.getElementById('conn');
  if (conn) conn.hidden = viewName === 'pairing';
  view.classList.toggle('no-tabbar', viewName === 'pairing');
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tab === (meta.tab || ''));
  });
  window.scrollTo(0, 0);
  const ctx = { seq, view: viewName, params, alive: () => seq === state.renderSeq };
  try {
    await VIEWS[viewName](view, params, ctx);
  } catch (err) {
    if (!ctx.alive() || (err && err.name === 'AbortError')) return;
    if (err && err.status === 401) return;
    clear(view);
    view.appendChild(h('div', { class: 'page' },
      h('div', { class: 'banner error' }, '页面加载失败：' + (err && err.message ? err.message : String(err))),
      h('button', { class: 'btn small', type: 'button', onclick: () => render() }, '重试'),
    ));
  }
}

export function refreshShell() {
  render();
}

/* ---------------------------------------------------------------- 弹层 */
export function openModal(build) {
  const root = document.getElementById('modal-root');
  return new Promise((resolve) => {
    const backdrop = h('div', { class: 'modal-backdrop' });
    const sheet = h('div', { class: 'modal-sheet', role: 'dialog', 'aria-modal': 'true' });
    let closed = false;
    const onKey = (event) => { if (event.key === 'Escape') close(null); };
    function close(value) {
      if (closed) return;
      closed = true;
      document.removeEventListener('keydown', onKey);
      backdrop.remove();
      resolve(value);
    }
    backdrop.addEventListener('click', (event) => { if (event.target === backdrop) close(null); });
    document.addEventListener('keydown', onKey);
    build(sheet, close);
    backdrop.appendChild(sheet);
    root.appendChild(backdrop);
  });
}

export function confirmDialog(message, { title = '请确认', confirmText = '确定', cancelText = '取消', danger = false } = {}) {
  return openModal((sheet, close) => {
    sheet.appendChild(h('h3', null, title));
    sheet.appendChild(h('div', { class: 'modal-body' }, message));
    sheet.appendChild(h('div', { class: 'modal-actions' },
      h('button', { class: 'btn ghost', type: 'button', onclick: () => close(false) }, cancelText),
      h('button', { class: 'btn ' + (danger ? 'danger' : 'primary'), type: 'button', onclick: () => close(true) }, confirmText),
    ));
  }).then((value) => value === true);
}

export function promptDialog(title, { label = '', value = '', placeholder = '', confirmText = '确定', multiline = false, allowEmpty = false } = {}) {
  return openModal((sheet, close) => {
    sheet.appendChild(h('h3', null, title));
    const input = multiline
      ? h('textarea', { class: 'textarea', placeholder, rows: 5 })
      : h('input', { class: 'input', type: 'text', placeholder, autocomplete: 'off' });
    input.value = value || '';
    const error = h('div', { class: 'banner error', hidden: true });
    const form = h('form', { class: 'field' },
      label ? h('label', null, label) : null,
      input,
      error,
      h('div', { class: 'modal-actions' },
        h('button', { class: 'btn ghost', type: 'button', onclick: () => close(null) }, '取消'),
        h('button', { class: 'btn primary', type: 'submit' }, confirmText),
      ),
    );
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const text = input.value;
      if (!allowEmpty && !text.trim()) {
        error.textContent = '内容不能为空';
        error.hidden = false;
        input.focus();
        return;
      }
      close(text);
    });
    sheet.appendChild(form);
    setTimeout(() => { try { input.focus(); } catch (err) { /* ignore */ } }, 60);
  });
}

export function infoSheet(title, content) {
  return openModal((sheet, close) => {
    sheet.appendChild(h('h3', null, title));
    const body = h('div', { class: 'modal-body' });
    if (typeof content === 'string') body.textContent = content;
    else if (content) body.appendChild(content);
    sheet.appendChild(body);
    sheet.appendChild(h('div', { class: 'modal-actions' },
      h('button', { class: 'btn primary', type: 'button', onclick: () => close(true) }, '关闭'),
    ));
  });
}

/* ------------------------------------------------------------- 复制/下载 */
export async function copyText(text) {
  const value = String(text || '');
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value);
      return true;
    }
  } catch (err) { /* fall through */ }
  try {
    const area = h('textarea', { style: { position: 'fixed', top: '-2000px', left: '0', opacity: '0' } });
    area.value = value;
    document.body.appendChild(area);
    area.focus();
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    if (ok) return true;
  } catch (err) { /* fall through */ }
  await infoSheet('请长按全选复制', value);
  return false;
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = h('a', { href: url, download: filename, style: { display: 'none' } });
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => { try { URL.revokeObjectURL(url); } catch (err) { /* ignore */ } }, 5000);
}

/* ------------------------------------------------------------ 富文本处理 */
const RICH_TOKEN = /<span style="(color|background-color):(#[0-9a-fA-F]{6})">|<\/span>|<(b|i|u)>|<\/(b|i|u)>|!\[([^\]\n]*)\]\(([^)\n]+)\)/gi;
const RICH_TEST = new RegExp(RICH_TOKEN.source, 'i');

export function hasRich(content) {
  RICH_TEST.lastIndex = 0;
  return RICH_TEST.test(String(content || ''));
}

function renderRichImage(alt, path) {
  const cleanPath = String(path || '').trim();
  const wrap = document.createElement('span');
  wrap.className = 'fig';
  const allowed = /^images\/articles\/[A-Za-z0-9._-]+\.(png|jpe?g|webp|gif|bmp)$/i.test(cleanPath);
  if (!allowed) {
    wrap.className = 'fig fig-missing';
    wrap.textContent = alt ? '[图片：' + alt + ']' : '[图片]';
    return wrap;
  }
  const img = document.createElement('img');
  img.loading = 'lazy';
  img.alt = alt || '文章图片';
  img.src = '/api/mobile/media?path=' + encodeURIComponent(cleanPath) + '&token=' + encodeURIComponent(state.token);
  img.addEventListener('error', () => {
    const missing = document.createElement('span');
    missing.className = 'fig-missing';
    missing.textContent = alt ? '[图片无法加载：' + alt + ']' : '[图片无法加载]';
    if (img.parentNode) img.parentNode.replaceChild(missing, img);
  }, { once: true });
  wrap.appendChild(img);
  return wrap;
}

/* StoryLoom 富文本标记 -> 安全 DOM。未知的 <...> 一律按普通文字显示（不解析为 HTML）。 */
export function renderRich(content) {
  const fragment = document.createDocumentFragment();
  const open = [];
  const parent = () => (open.length ? open[open.length - 1].el : fragment);
  const text = String(content || '');
  RICH_TOKEN.lastIndex = 0;
  let last = 0;
  let match;
  function closeTag(kind) {
    for (let i = open.length - 1; i >= 0; i -= 1) {
      if (open[i].kind === kind) { open.length = i; return; }
    }
  }
  while ((match = RICH_TOKEN.exec(text)) !== null) {
    if (match.index > last) parent().appendChild(document.createTextNode(text.slice(last, match.index)));
    last = RICH_TOKEN.lastIndex;
    if (match[1]) {
      const span = document.createElement('span');
      span.style[match[1] === 'color' ? 'color' : 'backgroundColor'] = match[2];
      parent().appendChild(span);
      open.push({ el: span, kind: 'span' });
    } else if (match[3]) {
      const tag = match[3].toLowerCase();
      const node = document.createElement(tag);
      parent().appendChild(node);
      open.push({ el: node, kind: tag });
    } else if (match[4]) {
      closeTag(match[4].toLowerCase());
    } else if (match[5] !== undefined) {
      parent().appendChild(renderRichImage(match[5], match[6]));
    } else {
      closeTag('span');
    }
  }
  if (last < text.length) parent().appendChild(document.createTextNode(text.slice(last)));
  return fragment;
}

export function richToPlain(content) {
  const text = String(content || '');
  RICH_TOKEN.lastIndex = 0;
  let out = '';
  let last = 0;
  let match;
  while ((match = RICH_TOKEN.exec(text)) !== null) {
    out += text.slice(last, match.index);
    last = RICH_TOKEN.lastIndex;
    if (match[5] !== undefined) out += match[5] ? '[图片：' + match[5] + ']' : '[图片]';
  }
  out += text.slice(last);
  return out;
}

/* ------------------------------------------------------------ 自动保存 */
export function createAutosave(saveFn, statusEl) {
  let debounceTimer = null;
  let maxTimer = null;
  let saving = false;
  let dirty = false;
  let disposed = false;
  let current = null;

  const setStatus = (text, kind) => {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.dataset.kind = kind || '';
  };
  setStatus('已保存', 'saved');

  function schedule(delay) {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(run, delay);
    if (!maxTimer) maxTimer = setTimeout(run, 5000);
  }

  function markDirty() {
    if (disposed) return;
    dirty = true;
    setStatus('有未保存的修改', 'dirty');
    schedule(800);
  }

  function run() {
    clearTimeout(debounceTimer);
    debounceTimer = null;
    clearTimeout(maxTimer);
    maxTimer = null;
    if (saving) {
      current = current.then(() => (dirty ? run() : undefined));
      return current;
    }
    if (!dirty) return Promise.resolve();
    dirty = false;
    saving = true;
    setStatus('保存中…', 'saving');
    current = (async () => {
      try {
        await saveFn();
        saving = false;
        if (dirty) {
          setStatus('有未保存的修改', 'dirty');
          schedule(800);
        } else {
          setStatus('已保存 ✓', 'saved');
        }
      } catch (err) {
        saving = false;
        dirty = true;
        if (err && err.status === 401) setStatus('保存失败：配对已失效', 'error');
        else setStatus('保存失败（点此重试）', 'error');
      }
    })();
    return current;
  }

  async function flush() {
    clearTimeout(debounceTimer);
    debounceTimer = null;
    clearTimeout(maxTimer);
    maxTimer = null;
    if (saving && current) { try { await current; } catch (err) { /* ignore */ } }
    if (dirty) {
      try { await run(); } catch (err) { /* ignore */ }
    }
  }

  function cancel() {
    disposed = true;
    clearTimeout(debounceTimer);
    clearTimeout(maxTimer);
    debounceTimer = null;
    maxTimer = null;
  }

  if (statusEl) {
    statusEl.addEventListener('click', () => { if (dirty && !saving) run(); });
  }
  return {
    markDirty,
    flush,
    cancel,
    get dirty() { return dirty; },
    get saving() { return saving; },
  };
}

/* ------------------------------------------------------------ 图片预处理 */
export function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
}

function loadImageElement(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('图片解码失败'));
    img.src = src;
  });
}

/* 把相册图片压到长边 1600px 的 JPEG，降低局域网传输耗时；失败则回退原图。 */
export async function prepareImageFile(file) {
  if (file.size > 20 * 1024 * 1024) throw new Error('图片超过 20 MB 限制');
  const dataUrl = await readFileAsDataURL(file);
  try {
    const img = await loadImageElement(dataUrl);
    const width = img.naturalWidth || img.width;
    const height = img.naturalHeight || img.height;
    if (width && height) {
      const scale = Math.min(1, 1600 / Math.max(width, height));
      const w = Math.max(1, Math.round(width * scale));
      const hgt = Math.max(1, Math.round(height * scale));
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = hgt;
      const ctx2d = canvas.getContext('2d');
      if (ctx2d) {
        ctx2d.fillStyle = '#ffffff';
        ctx2d.fillRect(0, 0, w, hgt);
        ctx2d.drawImage(img, 0, 0, w, hgt);
        const out = canvas.toDataURL('image/jpeg', 0.86);
        if (out && out.startsWith('data:image/jpeg') && out.length <= dataUrl.length * 1.3) {
          return { dataUrl: out, base64: out.split(',')[1] || '' };
        }
      }
    }
  } catch (err) { /* 回退原图 */ }
  const index = dataUrl.indexOf(',');
  return { dataUrl, base64: index >= 0 ? dataUrl.slice(index + 1) : '' };
}

/* ------------------------------------------------------- 外壳事件绑定 */
export function bindShell() {
  const back = document.getElementById('tb-back');
  if (back) back.addEventListener('click', () => goBack());
  const refresh = document.getElementById('tb-refresh');
  if (refresh) {
    refresh.addEventListener('click', async () => {
      await flushBeforeLeaveAsync();
      await ping();
      try { await loadInfo(true); } catch (err) { /* ignore */ }
      if (state.view !== 'pairing') toast('已刷新');
      render();
    });
  }
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;
      if (state.view === tab) {
        if (typeof state.viewRefresh === 'function') { try { state.viewRefresh(); } catch (err) { /* ignore */ } }
        else render();
        return;
      }
      go(tab, {});
    });
  });
  window.addEventListener('popstate', () => { flushBeforeLeave(); render(); });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      flushBeforeLeave();
    } else {
      ping();
      if (typeof state.viewRefresh === 'function') {
        try { state.viewRefresh(); } catch (err) { /* ignore */ }
      }
    }
  });
  window.addEventListener('pagehide', () => { flushBeforeLeave(); });
  window.addEventListener('beforeunload', (event) => {
    let dirty = false;
    try { if (typeof state.beforeUnloadGuard === 'function' && state.beforeUnloadGuard()) dirty = true; } catch (err) { /* ignore */ }
    if (state.activeAutosave && state.activeAutosave.dirty) dirty = true;
    if (!dirty) return;
    flushBeforeLeave();
    event.preventDefault();
    event.returnValue = '';
  });
  setInterval(() => { if (document.visibilityState === 'visible' && state.token) ping(); }, 20000);
}

/* 通用：把错误显示到给定容器 */
export function showError(container, err) {
  const message = err && err.message ? err.message : String(err);
  container.appendChild(h('div', { class: 'banner error' }, message));
}

export function loadingNode(text) {
  return h('div', { class: 'loading' }, h('span', { class: 'spinner' }), text || '加载中…');
}

export function emptyNode(icon, text) {
  return h('div', { class: 'empty' }, icon ? h('span', { class: 'big' }, icon) : null, text);
}
