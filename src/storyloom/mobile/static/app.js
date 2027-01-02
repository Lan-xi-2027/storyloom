/* StoryLoom 手机版入口：读取配对令牌、绑定外壳事件、渲染首个视图。 */

import { bindShell, render, state, ping, loadInfo, TOKEN_KEY } from './core.js';
import './views-main.js';
import './views-more.js';

function readTokenFromUrl() {
  try {
    const params = new URLSearchParams(location.search);
    const token = (params.get('token') || '').trim();
    if (token) {
      // 配对后立即把令牌从地址栏移除，避免留在截图 / 历史记录里。
      params.delete('token');
      const query = params.toString();
      history.replaceState(null, '', location.pathname + (query ? '?' + query : '') + location.hash);
    }
    return token;
  } catch (err) {
    return '';
  }
}

async function boot() {
  bindShell();
  const urlToken = readTokenFromUrl();
  let stored = '';
  try { stored = localStorage.getItem(TOKEN_KEY) || ''; } catch (err) { stored = ''; }
  state.token = urlToken || stored;
  if (urlToken) {
    try { localStorage.setItem(TOKEN_KEY, urlToken); } catch (err) { /* 隐私模式可能禁用存储 */ }
  }
  history.replaceState({ view: state.token ? 'library' : 'pairing', params: {}, depth: 0 }, '');
  ping();
  render();
  if (state.token) {
    try {
      await loadInfo(true);
    } catch (err) {
      // 401 已由 core 的 handleUnauthorized 切到配对页；网络错误由连接状态显示。
    }
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => { boot(); });
} else {
  boot();
}
