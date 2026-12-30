let translations = {};
let activeLanguage = 'en-US';

export function configureI18n(catalogs, preference = 'auto') {
  translations = catalogs;
  setLanguage(preference);
}

export function setLanguage(preference) {
  activeLanguage = preference === 'auto'
    ? (navigator.language.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US')
    : preference;
  if (!translations[activeLanguage]) activeLanguage = 'en-US';
  document.documentElement.lang = activeLanguage;
  document.dispatchEvent(new CustomEvent('storyloom:language', { detail: activeLanguage }));
}

export function language() {
  return activeLanguage;
}

export function t(key, values = {}) {
  let text = translations[activeLanguage]?.[key] ?? translations['en-US']?.[key] ?? key;
  for (const [name, value] of Object.entries(values)) {
    text = text.replaceAll(`{${name}}`, String(value));
  }
  return text;
}
