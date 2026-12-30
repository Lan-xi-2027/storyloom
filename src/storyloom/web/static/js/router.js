const routes = new Map();
let notFoundHandler;
let currentCleanup;

export function route(path, handler) {
  routes.set(path, handler);
}

export function notFound(handler) {
  notFoundHandler = handler;
}

export async function renderRoute() {
  if (typeof currentCleanup === 'function') currentCleanup();
  currentCleanup = null;
  const hash = location.hash.slice(1) || 'articles';
  const [path, ...params] = hash.split('/');
  const handler = routes.get(path) || notFoundHandler;
  document.querySelectorAll('#navigation a').forEach(link => {
    link.classList.toggle('active', link.getAttribute('href') === `#${path}`);
  });
  currentCleanup = await handler?.(...params);
}

export function startRouter() {
  window.addEventListener('hashchange', renderRoute);
  return renderRoute();
}
