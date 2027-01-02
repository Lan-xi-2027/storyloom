/* StoryLoom 手机版 —— 主视图：文章库、编辑器、章节、AI 写作、AI 助手、角色档案。 */

import {
  api,
  streamSSE,
  h,
  clear,
  segmented,
  toast,
  go,
  goBack,
  updateRouteParams,
  render,
  loadInfo,
  formatTime,
  prettyJson,
  confirmDialog,
  promptDialog,
  openModal,
  renderRich,
  richToPlain,
  hasRich,
  createAutosave,
  prepareImageFile,
  state,
  registerView,
  loadingNode,
  emptyNode,
  flushBeforeLeaveAsync,
} from './core.js';

/* ================================================================ 文章库 */
async function renderLibrary(view, params, ctx) {
  const searchInput = h('input', {
    class: 'input', type: 'search', placeholder: '搜索标题或正文', 'aria-label': '搜索文章', enterkeyhint: 'search',
  });
  const listWrap = h('div', { class: 'list' });
  const listCard = h('div', { class: 'card pad0' }, listWrap);
  const countLabel = h('span', { class: 'subtle' });
  let timer = null;

  const newBtn = h('button', { class: 'btn primary small', type: 'button' }, '＋ 新建');
  newBtn.addEventListener('click', async () => {
    const title = await promptDialog('新建文章', { label: '文章标题', placeholder: '输入标题', confirmText: '创建' });
    if (title === null) return;
    try {
      const article = await api('/api/articles', { method: 'POST', body: { title: title.trim(), content: '', format: 'markdown' } });
      toast('已创建');
      go('article', { id: article.id });
    } catch (err) {
      toast('创建失败：' + err.message, 'error');
    }
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, '文章库'),
        h('div', { class: 'page-sub' }, '与电脑端共用同一份内容，实时同步'),
      ),
      newBtn,
    ),
    searchInput,
    h('div', { class: 'row between' }, countLabel, h('span', { class: 'subtle' }, '点击打开 · 自动保存')),
    listCard,
  ));

  async function load(q) {
    try {
      const data = await api('/api/mobile/library?q=' + encodeURIComponent(q || ''));
      if (!ctx.alive()) return;
      const items = (data && data.items) || [];
      countLabel.textContent = items.length ? '共 ' + items.length + ' 篇' : '';
      clear(listWrap);
      if (!items.length) {
        listWrap.appendChild(emptyNode('▤', q ? '没有找到匹配「' + q + '」的文章' : '还没有文章。点右上角「＋ 新建」开始写作，或在电脑端新建。'));
        return;
      }
      for (const item of items) {
        const count = Array.isArray(item.chapters) ? item.chapters.length : 0;
        const excerpt = richToPlain(item.excerpt || '').replace(/\s+/g, ' ').trim();
        listWrap.appendChild(h('button', {
          class: 'list-item article-item', type: 'button', onclick: () => go('article', { id: item.id }),
        },
          h('div', { class: 'li-main' },
            h('div', { class: 'li-title' }, item.title || '未命名'),
            excerpt ? h('div', { class: 'li-sub' }, excerpt.slice(0, 120)) : null,
            h('div', { class: 'li-meta' },
              h('span', null, formatTime(item.updated_at)),
              count ? h('span', { class: 'badge' }, '章节 ' + count) : null,
              h('span', { class: 'badge' }, item.format === 'text' ? '纯文本' : '富文本'),
            ),
          ),
          h('span', { class: 'chev' }, '›'),
        ));
      }
    } catch (err) {
      if (!ctx.alive() || err.status === 401) return;
      clear(listWrap);
      listWrap.appendChild(h('div', { class: 'empty' }, '加载失败：' + err.message));
    }
  }

  searchInput.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => load(searchInput.value.trim()), 280);
  });
  state.viewCleanup = () => { clearTimeout(timer); };
  state.viewRefresh = () => { load(searchInput.value.trim()); };
  await load('');
}

/* ============================================================== 文章编辑 */
async function renderArticle(view, params, ctx) {
  const articleId = Number(params.id);
  await flushBeforeLeaveAsync();
  view.appendChild(h('div', { class: 'page' }, loadingNode('正在加载文章…')));
  let current;
  try {
    current = await api('/api/articles/' + articleId);
  } catch (err) {
    if (!ctx.alive() || err.status === 401) return;
    clear(view);
    view.appendChild(h('div', { class: 'page' },
      h('div', { class: 'banner error' }, err.status === 404 ? '文章不存在或已被删除。' : '加载失败：' + err.message),
      h('button', { class: 'btn small', type: 'button', onclick: () => go('library', {}, { replace: true }) }, '返回文章库'),
    ));
    return;
  }
  if (!ctx.alive()) return;
  clear(view);

  let mode = hasRich(current.content) ? 'read' : 'edit';

  const titleInput = h('input', { class: 'input', type: 'text', placeholder: '文章标题', maxlength: '300', 'aria-label': '文章标题' });
  titleInput.value = current.title || '';
  const statusEl = h('span', { class: 'save-status', role: 'status' }, '已保存');
  const metaLine = h('span', { class: 'subtle' }, '更新于 ' + formatTime(current.updated_at));
  const formatBadge = h('span', { class: 'badge' }, '');
  const wordsEl = h('span', { class: 'subtle' });
  const contentArea = h('textarea', { class: 'textarea tall', placeholder: '开始写作…', 'aria-label': '正文' });
  contentArea.value = current.content || '';
  const preview = h('div', { class: 'rich rich-view' });
  const richNotice = h('div', { class: 'banner warn', hidden: true });
  const convertBtn = h('button', { class: 'btn tiny soft', type: 'button', style: { marginTop: '8px' } }, '转为纯文本编辑');
  richNotice.append(
    h('div', null, '本文含富文本标记（加粗、颜色、图片等）。编辑框里显示的是原始标记，保存时会原样保留——请不要删除 <b>、<span style=…>、![…](…) 等标记，否则对应格式会丢失。'),
    convertBtn,
  );

  const modeSeg = segmented([['read', '阅读'], ['edit', '编辑']], mode, (next) => { void changeMode(next); });

  const autosave = createAutosave(async () => {
    const title = titleInput.value.trim();
    if (!title) {
      toast('标题不能为空', 'error');
      throw new Error('标题不能为空');
    }
    const updated = await api('/api/articles/' + articleId, { method: 'PATCH', body: { title, content: contentArea.value } });
    if (updated) {
      current = Object.assign({}, current, updated);
      metaLine.textContent = '更新于 ' + formatTime(updated.updated_at);
    }
  }, statusEl);
  state.activeAutosave = autosave;

  function paintRichState() {
    const rich = hasRich(contentArea.value);
    formatBadge.textContent = rich ? '含富文本格式' : '纯文本';
    formatBadge.classList.toggle('primary', rich);
    richNotice.hidden = !(mode === 'edit' && rich);
  }
  function paintWords() {
    const plain = richToPlain(contentArea.value).replace(/\s+/g, '');
    wordsEl.textContent = '约 ' + plain.length + ' 字';
    paintRichState();
  }
  function paintPreview() {
    clear(preview);
    const content = contentArea.value;
    if (!content) {
      preview.appendChild(h('span', { class: 'subtle' }, '（正文为空）'));
      return;
    }
    preview.appendChild(renderRich(content));
  }
  function applyMode() {
    const editing = mode === 'edit';
    titleInput.readOnly = !editing;
    contentArea.hidden = !editing;
    preview.hidden = editing;
    if (!editing) paintPreview();
    paintRichState();
  }
  async function changeMode(next) {
    if (next === mode) return;
    if (mode === 'edit' && next === 'read') {
      await autosave.flush();
    }
    if (!ctx.alive()) return;
    mode = next === 'edit' ? 'edit' : 'read';
    applyMode();
  }
  convertBtn.addEventListener('click', () => {
    contentArea.value = richToPlain(contentArea.value);
    autosave.markDirty();
    paintWords();
    toast('已转为纯文本编辑，保存后原文的富文本格式将被替换');
  });
  titleInput.addEventListener('input', () => { autosave.markDirty(); });
  contentArea.addEventListener('input', () => { autosave.markDirty(); paintWords(); });

  /* 章节 */
  const chaptersWrap = h('div', { class: 'list' });
  const chaptersCard = h('div', { class: 'card pad0' });
  const addChapterBtn = h('button', { class: 'btn small soft', type: 'button' }, '＋ 新建章节');
  addChapterBtn.addEventListener('click', addChapter);

  function paintChapters() {
    clear(chaptersWrap);
    const chapters = current.chapters || [];
    if (!chapters.length) {
      chaptersWrap.appendChild(h('div', { class: 'empty' }, '还没有章节。章节与正文分开保存，适合分卷 / 分章。'));
      return;
    }
    for (const chapter of chapters) {
      chaptersWrap.appendChild(h('div', { class: 'chapter-item' },
        h('span', { class: 'ch-title', role: 'button', tabindex: '0', onclick: () => go('chapter', { articleId, chapterId: chapter.id }) }, chapter.title || '未命名章节'),
        h('span', { class: 'subtle' }, formatTime(chapter.updated_at)),
        h('button', { class: 'icon-btn danger', type: 'button', title: '删除章节', onclick: () => deleteChapter(chapter) }, '删除'),
      ));
    }
  }
  async function refreshArticle() {
    try {
      const latest = await api('/api/articles/' + articleId);
      if (!ctx.alive()) return;
      current = Object.assign({}, current, latest);
      paintChapters();
    } catch (err) {
      if (!ctx.alive() || err.status === 401) return;
      toast('刷新失败：' + err.message, 'error');
    }
  }
  async function addChapter() {
    const title = await promptDialog('新建章节', { label: '章节标题', placeholder: '例如：第一章 启程', confirmText: '创建' });
    if (title === null) return;
    try {
      await api('/api/articles/' + articleId + '/chapters', { method: 'POST', body: { title: title.trim(), content: '' } });
      await refreshArticle();
      toast('已创建章节');
    } catch (err) {
      toast('创建章节失败：' + err.message, 'error');
    }
  }
  async function deleteChapter(chapter) {
    const ok = await confirmDialog('确定删除章节「' + (chapter.title || '未命名章节') + '」吗？删除后无法恢复（不影响文章正文）。', { title: '删除章节', confirmText: '删除', danger: true });
    if (!ok) return;
    try {
      await api('/api/articles/chapters/' + chapter.id, { method: 'DELETE' });
      await refreshArticle();
      toast('章节已删除');
    } catch (err) {
      toast('删除失败：' + err.message, 'error');
    }
  }
  async function deleteArticle() {
    const ok = await confirmDialog('确定删除《' + (titleInput.value.trim() || current.title || '未命名') + '》吗？删除后无法恢复（除非有备份）。', { title: '删除文章', confirmText: '删除', danger: true });
    if (!ok) return;
    autosave.cancel();
    state.activeAutosave = null;
    try {
      await api('/api/articles/' + articleId, { method: 'DELETE' });
      toast('文章已删除');
      go('library', {}, { replace: true });
    } catch (err) {
      toast('删除失败：' + err.message, 'error');
      state.activeAutosave = autosave;
    }
  }

  chaptersCard.append(
    h('div', { class: 'row between', style: { padding: '12px 14px 6px' } },
      h('div', { class: 'card-title', style: { margin: '0' } }, h('span', { class: 'bar' }), '章节'),
      addChapterBtn,
    ),
    chaptersWrap,
  );

  const editorCard = h('div', { class: 'card' },
    h('div', { class: 'field' }, h('label', null, '标题'), titleInput),
    h('div', { class: 'row between top' },
      h('div', { class: 'editor-bar' }, modeSeg),
      h('div', { class: 'editor-bar' }, statusEl, wordsEl),
    ),
    h('div', { class: 'divider', style: { margin: '10px 0' } }),
    richNotice,
    contentArea,
    preview,
    h('div', { class: 'row between', style: { marginTop: '8px' } },
      formatBadge,
      h('span', { class: 'subtle' }, '自动保存：停笔约 0.8 秒后保存，最长 5 秒内落盘'),
    ),
  );

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between' },
      h('div', { class: 'row' }, h('span', { class: 'badge' }, '文章 #' + articleId), metaLine),
      h('button', { class: 'icon-btn danger', type: 'button', onclick: deleteArticle }, '删除文章'),
    ),
    editorCard,
    chaptersCard,
  ));

  paintWords();
  applyMode();
  paintChapters();

  state.viewCleanup = () => { autosave.cancel(); };
}

/* ================================================================== 章节 */
async function renderChapter(view, params, ctx) {
  const articleId = Number(params.articleId);
  const chapterId = Number(params.chapterId);
  await flushBeforeLeaveAsync();
  view.appendChild(h('div', { class: 'page' }, loadingNode('正在加载章节…')));
  let article;
  let chapter;
  try {
    article = await api('/api/articles/' + articleId);
    chapter = (article.chapters || []).find((item) => Number(item.id) === chapterId);
  } catch (err) {
    if (!ctx.alive() || err.status === 401) return;
    clear(view);
    view.appendChild(h('div', { class: 'page' }, h('div', { class: 'banner error' }, '加载失败：' + err.message)));
    return;
  }
  if (!ctx.alive()) return;
  if (!chapter) {
    clear(view);
    view.appendChild(h('div', { class: 'page' },
      h('div', { class: 'banner error' }, '章节不存在或已被删除。'),
      h('button', { class: 'btn small', type: 'button', onclick: () => go('article', { id: articleId }, { replace: true }) }, '返回文章'),
    ));
    return;
  }
  clear(view);

  let mode = hasRich(chapter.content) ? 'read' : 'edit';
  const titleInput = h('input', { class: 'input', type: 'text', placeholder: '章节标题', maxlength: '300', 'aria-label': '章节标题' });
  titleInput.value = chapter.title || '';
  const statusEl = h('span', { class: 'save-status', role: 'status' }, '已保存');
  const metaLine = h('span', { class: 'subtle' }, '更新于 ' + formatTime(chapter.updated_at));
  const wordsEl = h('span', { class: 'subtle' });
  const contentArea = h('textarea', { class: 'textarea tall', placeholder: '开始写作…', 'aria-label': '章节正文' });
  contentArea.value = chapter.content || '';
  const preview = h('div', { class: 'rich rich-view' });
  const richNotice = h('div', { class: 'banner warn', hidden: true });
  const convertBtn = h('button', { class: 'btn tiny soft', type: 'button', style: { marginTop: '8px' } }, '转为纯文本编辑');
  richNotice.append(
    h('div', null, '本章含富文本标记（加粗、颜色、图片等）。编辑框里显示原始标记，保存时原样保留，请不要删除这些标记。'),
    convertBtn,
  );
  const modeSeg = segmented([['read', '阅读'], ['edit', '编辑']], mode, (next) => { void changeMode(next); });

  const autosave = createAutosave(async () => {
    const title = titleInput.value.trim();
    if (!title) {
      toast('章节标题不能为空', 'error');
      throw new Error('章节标题不能为空');
    }
    const updated = await api('/api/articles/chapters/' + chapterId, { method: 'PATCH', body: { title, content: contentArea.value } });
    if (updated) metaLine.textContent = '更新于 ' + formatTime(updated.updated_at);
  }, statusEl);
  state.activeAutosave = autosave;

  function paintRichState() {
    richNotice.hidden = !(mode === 'edit' && hasRich(contentArea.value));
  }
  function paintWords() {
    wordsEl.textContent = '约 ' + richToPlain(contentArea.value).replace(/\s+/g, '').length + ' 字';
    paintRichState();
  }
  function paintPreview() {
    clear(preview);
    if (!contentArea.value) {
      preview.appendChild(h('span', { class: 'subtle' }, '（正文为空）'));
      return;
    }
    preview.appendChild(renderRich(contentArea.value));
  }
  function applyMode() {
    const editing = mode === 'edit';
    titleInput.readOnly = !editing;
    contentArea.hidden = !editing;
    preview.hidden = editing;
    if (!editing) paintPreview();
    paintRichState();
  }
  async function changeMode(next) {
    if (next === mode) return;
    if (mode === 'edit' && next === 'read') await autosave.flush();
    if (!ctx.alive()) return;
    mode = next === 'edit' ? 'edit' : 'read';
    applyMode();
  }
  convertBtn.addEventListener('click', () => {
    contentArea.value = richToPlain(contentArea.value);
    autosave.markDirty();
    paintWords();
    toast('已转为纯文本编辑，保存后本章的富文本格式将被替换');
  });
  titleInput.addEventListener('input', () => autosave.markDirty());
  contentArea.addEventListener('input', () => { autosave.markDirty(); paintWords(); });

  async function deleteChapter() {
    const ok = await confirmDialog('确定删除章节「' + (titleInput.value.trim() || chapter.title || '未命名章节') + '」吗？删除后无法恢复。', { title: '删除章节', confirmText: '删除', danger: true });
    if (!ok) return;
    autosave.cancel();
    state.activeAutosave = null;
    try {
      await api('/api/articles/chapters/' + chapterId, { method: 'DELETE' });
      toast('章节已删除');
      go('article', { id: articleId }, { replace: true });
    } catch (err) {
      toast('删除失败：' + err.message, 'error');
      state.activeAutosave = autosave;
    }
  }

  const card = h('div', { class: 'card' },
    h('div', { class: 'field' }, h('label', null, '章节标题'), titleInput),
    h('div', { class: 'row between top' },
      h('div', { class: 'editor-bar' }, modeSeg),
      h('div', { class: 'editor-bar' }, statusEl, wordsEl),
    ),
    h('div', { class: 'divider', style: { margin: '10px 0' } }),
    richNotice,
    contentArea,
    preview,
    h('div', { class: 'row between', style: { marginTop: '8px' } },
      h('span', { class: 'subtle' }, '所属文章：' + (article.title || '未命名')),
      h('span', { class: 'subtle' }, '自动保存'),
    ),
  );
  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between' },
      h('div', { class: 'row' },
        h('button', { class: 'btn tiny ghost', type: 'button', onclick: () => go('article', { id: articleId }, { replace: true }) }, '‹ 返回文章'),
        h('span', { class: 'badge' }, '章节 #' + chapterId),
        metaLine,
      ),
      h('button', { class: 'icon-btn danger', type: 'button', onclick: deleteChapter }, '删除章节'),
    ),
    card,
  ));
  paintWords();
  applyMode();
  state.viewCleanup = () => { autosave.cancel(); };
}

/* ================================================================ AI 写作 */
async function renderWriting(view, params, ctx) {
  let info = null;
  try { info = await loadInfo(); } catch (err) { if (err.status === 401) return; }
  if (!ctx.alive()) return;
  let articles = [];
  try { articles = (await api('/api/articles')).items || []; } catch (err) { if (err.status === 401) return; }
  if (!ctx.alive()) return;
  let characters = [];
  try { characters = (await api('/api/characters')).items || []; } catch (err) { if (err.status === 401) return; }
  if (!ctx.alive()) return;

  let currentMode = 'continue';
  let sourceArticleId = null;
  let controller = null;
  let resultText = '';
  let running = false;

  const modeSeg = segmented([['continue', '续写'], ['rewrite', '改写']], 'continue', (value) => { currentMode = value; });
  const articleSelect = h('select', { class: 'input' },
    h('option', { value: '' }, '不带入文章（手动粘贴正文）'),
    ...articles.map((a) => h('option', { value: String(a.id) }, a.title || '未命名')),
  );
  const sourceInput = h('textarea', { class: 'textarea tall', placeholder: '粘贴或输入要续写 / 改写的正文…', 'aria-label': '来源正文' });
  const instructionInput = h('input', { class: 'input', type: 'text', placeholder: '补充要求（可选）：如 更紧张一些、保留第一人称、多写环境…', maxlength: '2000' });
  const chipsWrap = h('div', { class: 'chips' });
  const selectedChars = new Set();
  for (const c of characters) {
    const chip = h('button', { class: 'chip', type: 'button', title: c.role || '' }, c.name);
    chip.addEventListener('click', () => {
      if (selectedChars.has(c.id)) { selectedChars.delete(c.id); chip.classList.remove('on'); }
      else { selectedChars.add(c.id); chip.classList.add('on'); }
    });
    chipsWrap.appendChild(chip);
  }
  if (!characters.length) chipsWrap.appendChild(h('span', { class: 'subtle' }, '还没有角色档案，可在「角色」里新建。'));

  articleSelect.addEventListener('change', async () => {
    const id = articleSelect.value ? Number(articleSelect.value) : null;
    sourceArticleId = id;
    updateAppendState();
    if (!id) return;
    try {
      const article = await api('/api/articles/' + id);
      if (!ctx.alive()) return;
      sourceInput.value = article.content || '';
      toast('已带入《' + (article.title || '未命名') + '》的正文');
    } catch (err) {
      if (err.status !== 401) toast('带入文章失败：' + err.message, 'error');
    }
  });

  const outputText = h('div', { class: 'stream-text' });
  const outputMsg = h('div');
  const outputState = h('span', { class: 'subtle' }, '');
  const saveNewBtn = h('button', { class: 'btn small primary', type: 'button', disabled: true }, '保存为新文章');
  const appendBtn = h('button', { class: 'btn small', type: 'button', disabled: true }, '追加到带入的文章');
  const outputCard = h('div', { class: 'card', hidden: true },
    h('div', { class: 'row between' },
      h('div', { class: 'card-title', style: { margin: '0' } }, h('span', { class: 'bar' }), '生成结果'),
      outputState,
    ),
    h('div', { class: 'divider', style: { margin: '10px 0' } }),
    outputText,
    outputMsg,
    h('div', { class: 'row', style: { marginTop: '10px' } }, saveNewBtn, appendBtn),
  );

  function updateAppendState() {
    const hasText = resultText.trim().length > 0;
    saveNewBtn.disabled = !hasText || running;
    appendBtn.disabled = !hasText || running || !sourceArticleId;
  }

  const genBtn = h('button', { class: 'btn primary block', type: 'button' }, '开始生成');
  const stopBtn = h('button', { class: 'btn danger block', type: 'button', hidden: true }, '停止生成');
  stopBtn.addEventListener('click', () => { if (controller) { try { controller.abort(); } catch (err) { /* ignore */ } } });

  async function generate() {
    if (running) return;
    const text = sourceInput.value.trim();
    if (!text) {
      toast('请先输入正文，或从文章带入', 'error');
      sourceInput.focus();
      return;
    }
    running = true;
    controller = new AbortController();
    resultText = '';
    clear(outputMsg);
    outputText.textContent = '';
    outputText.classList.add('cursor');
    outputCard.hidden = false;
    outputState.textContent = '生成中…';
    genBtn.disabled = true;
    stopBtn.hidden = false;
    updateAppendState();
    outputMsg.appendChild(h('div', { class: 'loading inline' }, h('span', { class: 'spinner' }), 'AI 正在写作，结果会实时显示…'));
    try { outputCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (err) { /* ignore */ }
    let errorText = '';
    let cancelled = false;
    try {
      await streamSSE('/api/writing/generate', {
        body: {
          mode: currentMode,
          text,
          instruction: instructionInput.value.trim(),
          article_id: sourceArticleId || undefined,
          character_ids: Array.from(selectedChars),
          stream: true,
        },
        signal: controller.signal,
      }, (event, data) => {
        if (event === 'delta') {
          resultText += String(data.text || '');
          outputText.textContent = resultText;
        } else if (event === 'error') {
          errorText = String(data.message || data.kind || '生成失败');
        } else if (event === 'cancelled') {
          cancelled = true;
        }
      });
    } catch (err) {
      if (err && err.name === 'AbortError') cancelled = true;
      else if (err && err.status === 401) return;
      else errorText = err && err.message ? err.message : String(err);
    }
    if (!ctx.alive()) return;
    running = false;
    controller = null;
    outputText.classList.remove('cursor');
    genBtn.disabled = false;
    stopBtn.hidden = true;
    clear(outputMsg);
    if (errorText) {
      outputMsg.appendChild(h('div', { class: 'banner error', style: { marginTop: '10px' } }, '生成失败：' + errorText));
      outputState.textContent = '生成失败';
    } else if (cancelled) {
      outputState.textContent = resultText ? '已停止（已生成内容可保存）' : '已停止';
    } else {
      outputState.textContent = '生成完成';
    }
    updateAppendState();
  }
  genBtn.addEventListener('click', generate);

  saveNewBtn.addEventListener('click', async () => {
    const text = resultText.trim();
    if (!text) return;
    const firstLine = text.split('\n').map((line) => line.trim()).find((line) => line.length > 0) || '';
    const fallback = 'AI ' + (currentMode === 'rewrite' ? '改写' : '续写');
    const defaultTitle = firstLine ? firstLine.slice(0, 30) : fallback;
    const title = await promptDialog('保存为新文章', { label: '文章标题', value: defaultTitle, confirmText: '保存' });
    if (title === null) return;
    try {
      const article = await api('/api/articles', { method: 'POST', body: { title: title.trim(), content: text, format: 'text' } });
      toast('已保存为新文章');
      saveNewBtn.disabled = true;
      appendBtn.disabled = true;
      go('article', { id: article.id });
    } catch (err) {
      toast('保存失败：' + err.message, 'error');
    }
  });

  appendBtn.addEventListener('click', async () => {
    if (!sourceArticleId) {
      toast('请先在上方选择要追加到的文章', 'error');
      return;
    }
    const text = resultText.trim();
    if (!text) return;
    appendBtn.disabled = true;
    try {
      const article = await api('/api/articles/' + sourceArticleId);
      const base = String(article.content || '');
      const merged = base.replace(/\s+$/, '') + (base.trim() ? '\n\n' : '') + text;
      await api('/api/articles/' + sourceArticleId, { method: 'PATCH', body: { content: merged } });
      toast('已追加到《' + (article.title || '未命名') + '》');
      sourceInput.value = merged;
    } catch (err) {
      appendBtn.disabled = false;
      toast('追加失败：' + err.message, 'error');
    }
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, 'AI 写作'),
        h('div', { class: 'page-sub' }, '续写 / 改写，流式输出，可保存或追加到文章'),
      ),
      h('span', { class: 'badge primary' }, info && info.demo ? '演示模式' : '已接入 AI'),
    ),
    h('div', { class: 'banner' }, info ? ('模型：' + (info.provider || '') + (info.model ? ' / ' + info.model : '') + (info.demo ? '（离线演示模式，输出为示例文本）' : '')) : '模型信息暂不可用'),
    h('div', { class: 'card' },
      h('div', { class: 'field' }, h('label', null, '从文章带入（可选）'), articleSelect),
      h('div', { class: 'field' }, h('label', null, '来源正文 *'), sourceInput),
      h('div', { class: 'field' }, h('label', null, '模式'), modeSeg),
      h('div', { class: 'field' }, h('label', null, '补充要求'), instructionInput),
      h('div', { class: 'field', style: { marginBottom: '0' } }, h('label', null, '参考角色（可多选，会带入角色设定）'), chipsWrap),
    ),
    h('div', { class: 'row' }, h('div', { class: 'grow' }, genBtn), stopBtn),
    outputCard,
  ));

  state.viewCleanup = () => { if (controller) { try { controller.abort(); } catch (err) { /* ignore */ } } };
}

/* ================================================================ AI 助手 */
async function renderAgent(view, params, ctx) {
  const sessionId = params.session ? Number(params.session) : null;
  if (sessionId) {
    await renderAgentChat(view, params, ctx, sessionId);
    return;
  }
  await renderAgentList(view, params, ctx);
}

async function renderAgentList(view, params, ctx) {
  view.appendChild(h('div', { class: 'page' }, loadingNode('加载会话…')));
  let sessionData;
  let articleData;
  try { sessionData = await api('/api/agent/sessions'); } catch (err) { if (!ctx.alive() || err.status === 401) return; clear(view); view.appendChild(h('div', { class: 'page' }, h('div', { class: 'banner error' }, '加载会话失败：' + err.message))); return; }
  try { articleData = await api('/api/articles'); } catch (err) { articleData = { items: [] }; }
  if (!ctx.alive()) return;
  clear(view);

  const sessions = sessionData.items || [];
  const articles = articleData.items || [];
  const articleSelect = h('select', { class: 'input' },
    h('option', { value: '' }, '不关联文章'),
    ...articles.map((a) => h('option', { value: String(a.id) }, a.title || '未命名')),
  );
  const newBtn = h('button', { class: 'btn primary small', type: 'button' }, '＋ 新对话');
  newBtn.addEventListener('click', async () => {
    try {
      const created = await api('/api/agent/sessions', { method: 'POST', body: { title: '', article_id: articleSelect.value ? Number(articleSelect.value) : undefined } });
      toast('已创建会话');
      go('agent', { session: created.id });
    } catch (err) {
      toast('创建失败：' + err.message, 'error');
    }
  });
  const listWrap = h('div', { class: 'list' });
  const listCard = h('div', { class: 'card pad0' }, listWrap);

  function paint() {
    clear(listWrap);
    if (!sessions.length) {
      listWrap.appendChild(emptyNode('◆', '还没有会话。点「＋ 新对话」开始——可以让我续写、整理角色、检查关系或起草提示词。'));
      return;
    }
    for (const s of sessions) {
      const row = h('div', { class: 'list-item', role: 'button', tabindex: '0' },
        h('div', { class: 'li-main' },
          h('div', { class: 'li-title' }, s.title ? s.title : '新对话'),
          h('div', { class: 'li-meta' },
            h('span', null, formatTime(s.updated_at)),
            s.message_count ? h('span', { class: 'badge' }, s.message_count + ' 条消息') : null,
          ),
        ),
        h('button', { class: 'icon-btn danger', type: 'button', title: '删除会话' }, '删除'),
      );
      row.addEventListener('click', (event) => {
        if (event.target && event.target.closest && event.target.closest('button')) return;
        go('agent', { session: s.id });
      });
      row.addEventListener('keydown', (event) => { if (event.key === 'Enter') go('agent', { session: s.id }); });
      const del = row.querySelector('button');
      del.addEventListener('click', async (event) => {
        event.stopPropagation();
        const ok = await confirmDialog('确定删除这个会话吗？会话里的聊天记录会一起删除。', { title: '删除会话', confirmText: '删除', danger: true });
        if (!ok) return;
        try {
          await api('/api/agent/sessions/' + s.id, { method: 'DELETE' });
          const index = sessions.findIndex((item) => item.id === s.id);
          if (index >= 0) sessions.splice(index, 1);
          paint();
          toast('会话已删除');
        } catch (err) {
          toast('删除失败：' + err.message, 'error');
        }
      });
      listWrap.appendChild(row);
    }
  }
  paint();

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, 'AI 助手'),
        h('div', { class: 'page-sub' }, '流式对话 + 工具调用；手机端已禁用生图与图片库工具'),
      ),
      newBtn,
    ),
    h('div', { class: 'card tight' },
      h('div', { class: 'field', style: { marginBottom: '0' } },
        h('label', null, '新对话关联的文章（可选）'),
        articleSelect,
        h('div', { class: 'hint' }, '关联后助手会自动读取这篇文章作为上下文；会话里也可以随时更换。'),
      ),
    ),
    listCard,
  ));

  state.viewRefresh = async () => {
    try {
      const data = await api('/api/agent/sessions');
      if (!ctx.alive()) return;
      sessions.length = 0;
      for (const item of (data.items || [])) sessions.push(item);
      paint();
    } catch (err) { /* ignore */ }
  };
}

function toolDetailsNode({ name, args, result, ok }) {
  const mark = ok === false ? '✗' : (ok === true ? '✓' : '⏳');
  const markEl = h('span', { class: 'state-mark ' + (ok === true ? 'ok' : (ok === false ? 'bad' : '')) }, mark);
  const resultEl = h('pre', { class: 'tool-body' }, result === undefined || result === null ? '（无）' : prettyJson(result, 3200));
  const details = h('details', { class: 'tool' },
    h('summary', null, h('span', { class: 'tri' }, '▶'), markEl, ' 工具：' + (name || 'tool')),
    h('div', { class: 'tool-line' }, '参数'),
    h('pre', { class: 'tool-body' }, prettyJson(args || {}, 1600)),
    h('div', { class: 'tool-line' }, '结果'),
    resultEl,
  );
  details._markEl = markEl;
  details._resultEl = resultEl;
  return details;
}

async function renderAgentChat(view, params, ctx, sessionId) {
  await flushBeforeLeaveAsync();
  view.appendChild(h('div', { class: 'page' }, loadingNode('加载对话…')));
  let session;
  try {
    session = await api('/api/agent/sessions/' + sessionId);
  } catch (err) {
    if (!ctx.alive() || err.status === 401) return;
    clear(view);
    view.appendChild(h('div', { class: 'page' },
      h('div', { class: 'banner error' }, err.status === 404 ? '会话不存在或已被删除。' : '加载失败：' + err.message),
      h('button', { class: 'btn small', type: 'button', onclick: () => go('agent', {}, { replace: true }) }, '返回会话列表'),
    ));
    return;
  }
  if (!ctx.alive()) return;
  let articles = [];
  try { articles = (await api('/api/articles')).items || []; } catch (err) { /* 文章列表仅用于上下文选择 */ }
  if (!ctx.alive()) return;
  clear(view);

  let ctxArticleId = session.article_id !== null && session.article_id !== undefined ? Number(session.article_id) : null;
  let controller = null;
  let streaming = false;

  const messagesWrap = h('div', { class: 'messages' });
  const articleSelect = h('select', { class: 'input', value: ctxArticleId !== null ? String(ctxArticleId) : '' },
    h('option', { value: '' }, '不关联文章'),
    ...articles.map((a) => h('option', { value: String(a.id), selected: ctxArticleId === Number(a.id) }, a.title || '未命名')),
  );
  articleSelect.addEventListener('change', () => {
    ctxArticleId = articleSelect.value ? Number(articleSelect.value) : null;
    toast(ctxArticleId ? '下一条消息起使用所选文章作为上下文' : '已取消文章上下文');
  });

  function renderStoredMessage(msg) {
    if (msg.role === 'user') {
      return h('div', { class: 'msg user' },
        h('div', { class: 'bubble' }, msg.content || ''),
        h('div', { class: 'msg-meta' }, formatTime(msg.created_at)),
      );
    }
    if (msg.role === 'assistant') {
      const wrap = h('div', { class: 'msg assistant' });
      if (msg.content) wrap.appendChild(h('div', { class: 'bubble' }, msg.content));
      const calls = Array.isArray(msg.tool_calls) ? msg.tool_calls : [];
      for (const call of calls) {
        wrap.appendChild(toolDetailsNode({ name: call.name, args: call.arguments || {}, result: '（完整结果见下方工具记录）', ok: null }));
      }
      if (!msg.content && !calls.length) wrap.appendChild(h('div', { class: 'bubble' }, '（空回复）'));
      wrap.appendChild(h('div', { class: 'msg-meta' }, formatTime(msg.created_at)));
      return wrap;
    }
    if (msg.role === 'tool') {
      return h('div', { class: 'msg assistant' }, toolDetailsNode({
        name: msg.tool_name, args: msg.tool_args || {}, result: msg.tool_result, ok: msg.tool_ok === 1 || msg.tool_ok === true,
      }));
    }
    return null;
  }

  const stored = session.messages || [];
  for (const msg of stored) {
    const node = renderStoredMessage(msg);
    if (node) messagesWrap.appendChild(node);
  }
  if (!stored.length) {
    messagesWrap.appendChild(emptyNode('◆', '开始对话吧。试试：「帮我续写这篇文章」「整理一下角色档案」「检查关系网有没有遗漏」。'));
  }

  const input = h('textarea', { class: 'textarea', rows: 1, placeholder: '给助手发消息…', 'aria-label': '消息内容', enterkeyhint: 'send' });
  const sendBtn = h('button', { class: 'send-btn', type: 'button' }, '发送');
  function autoGrow() {
    input.style.height = 'auto';
    input.style.height = Math.min(140, Math.max(46, input.scrollHeight)) + 'px';
  }
  input.addEventListener('input', autoGrow);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!streaming) send();
    }
  });

  function nearBottom() {
    return (window.innerHeight + window.scrollY) >= (document.documentElement.scrollHeight - 180);
  }
  function scrollBottom(force) {
    if (!force && !nearBottom()) return;
    window.scrollTo({ top: document.documentElement.scrollHeight });
  }

  async function deleteSession() {
    const ok = await confirmDialog('确定删除这个会话吗？聊天记录会一起删除。', { title: '删除会话', confirmText: '删除', danger: true });
    if (!ok) return;
    if (controller) { try { controller.abort(); } catch (err) { /* ignore */ } }
    try {
      await api('/api/agent/sessions/' + sessionId, { method: 'DELETE' });
      toast('会话已删除');
      go('agent', {}, { replace: true });
    } catch (err) {
      toast('删除失败：' + err.message, 'error');
    }
  }

  async function send() {
    const text = input.value.trim();
    if (!text || streaming) return;
    streaming = true;
    controller = new AbortController();
    const placeholder = messagesWrap.querySelector('.empty');
    if (placeholder) placeholder.remove();
    const userNode = h('div', { class: 'msg user' },
      h('div', { class: 'bubble' }, text),
      h('div', { class: 'msg-meta' }, '刚刚'),
    );
    const bubble = h('div', { class: 'bubble streaming' });
    const toolWrap = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px', width: '100%' } });
    const assistantNode = h('div', { class: 'msg assistant' }, bubble, toolWrap);
    messagesWrap.append(userNode, assistantNode);
    input.value = '';
    autoGrow();
    sendBtn.textContent = '停止';
    sendBtn.classList.add('stop');
    input.disabled = true;
    scrollBottom(true);

    let assistantText = '';
    const toolNodes = new Map();
    const setBubble = () => {
      bubble.textContent = assistantText;
      bubble.hidden = !assistantText && toolWrap.childNodes.length === 0;
    };
    setBubble();
    try {
      await streamSSE('/api/agent/sessions/' + sessionId + '/messages', {
        body: { content: text, article_id: ctxArticleId !== null ? ctxArticleId : undefined },
        signal: controller.signal,
      }, (event, data) => {
        if (event === 'delta') {
          const piece = String(data.text || '');
          if (piece) {
            assistantText += piece;
            setBubble();
            scrollBottom(false);
          }
        } else if (event === 'tool_call') {
          const node = toolDetailsNode({ name: data.name, args: data.arguments || {}, result: '（执行中…）', ok: null });
          toolNodes.set(String(data.id || ''), node);
          toolWrap.appendChild(node);
          setBubble();
          scrollBottom(true);
        } else if (event === 'tool_result') {
          const node = toolNodes.get(String(data.id || ''));
          if (node) {
            if (node._resultEl) node._resultEl.textContent = data.result === undefined || data.result === null ? '（无）' : prettyJson(data.result, 3200);
            if (node._markEl) {
              const failed = data.ok === false;
              node._markEl.textContent = failed ? '✗' : '✓';
              node._markEl.className = 'state-mark ' + (failed ? 'bad' : 'ok');
            }
          }
          if (data.changed) state.dirtyDomains.add(String(data.changed));
          scrollBottom(false);
        } else if (event === 'error') {
          messagesWrap.appendChild(h('div', { class: 'msg assistant' }, h('div', { class: 'banner error' }, '助手出错：' + String(data.message || data.kind || '未知错误'))));
          scrollBottom(true);
        } else if (event === 'cancelled') {
          if (!assistantText) bubble.textContent = '（已停止）';
        }
      });
    } catch (err) {
      if (err && err.name === 'AbortError') {
        if (!assistantText) {
          bubble.hidden = false;
          bubble.textContent = '（已停止生成）';
        }
      } else if (err && err.status !== 401) {
        messagesWrap.appendChild(h('div', { class: 'msg assistant' }, h('div', { class: 'banner error' }, '发送失败：' + (err && err.message ? err.message : String(err)))));
      }
    }
    if (!ctx.alive()) return;
    streaming = false;
    controller = null;
    bubble.classList.remove('streaming');
    sendBtn.textContent = '发送';
    sendBtn.classList.remove('stop');
    input.disabled = false;
    if (assistantNode && !assistantNode.querySelector('.msg-meta')) {
      assistantNode.appendChild(h('div', { class: 'msg-meta' }, '刚刚'));
    }
    setBubble();
    scrollBottom(false);
    autoGrow();
  }
  sendBtn.addEventListener('click', () => {
    if (streaming) {
      if (controller) { try { controller.abort(); } catch (err) { /* ignore */ } }
      return;
    }
    send();
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', { class: 'grow' },
        h('div', { class: 'row' },
          h('button', { class: 'btn tiny ghost', type: 'button', onclick: () => go('agent', {}) }, '‹ 会话列表'),
          h('button', { class: 'btn tiny ghost', type: 'button', onclick: deleteSession }, '删除会话'),
        ),
        h('div', { class: 'bold', style: { fontSize: '16px', overflowWrap: 'anywhere' } }, session.title || '新对话'),
      ),
      h('span', { class: 'badge' }, '会话 #' + sessionId),
    ),
    h('div', { class: 'card tight' },
      h('div', { class: 'field', style: { marginBottom: '0' } }, h('label', null, '文章上下文'), articleSelect),
    ),
    messagesWrap,
    h('div', { class: 'chat-input-bar' }, input, sendBtn),
  ));
  setTimeout(() => { try { scrollBottom(true); autoGrow(); } catch (err) { /* ignore */ } }, 80);

  state.viewCleanup = () => { if (controller) { try { controller.abort(); } catch (err) { /* ignore */ } } };
}

/* ================================================================ 角色档案 */
async function renderCharacters(view, params, ctx) {
  const searchInput = h('input', { class: 'input', type: 'search', placeholder: '搜索名字、别名、身份、简介', 'aria-label': '搜索角色' });
  const listWrap = h('div', { class: 'list' });
  const listCard = h('div', { class: 'card pad0' }, listWrap);
  const countLabel = h('span', { class: 'subtle' });
  let timer = null;

  const newBtn = h('button', { class: 'btn primary small', type: 'button' }, '＋ 新建');
  newBtn.addEventListener('click', () => go('character', {}));
  const extractBtn = h('button', { class: 'btn soft small', type: 'button' }, 'AI 提取');
  extractBtn.addEventListener('click', () => { void openExtractSheet(ctx); });
  const organizeBtn = h('button', { class: 'btn soft small', type: 'button' }, 'AI 整理');
  organizeBtn.addEventListener('click', () => { openOrganizeSheet(ctx); });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, '角色档案'),
        h('div', { class: 'page-sub' }, '长相、服装设定、AI 提取与合并都在这里'),
      ),
      newBtn,
    ),
    h('div', { class: 'row' }, extractBtn, organizeBtn),
    searchInput,
    h('div', { class: 'row between' }, countLabel, h('span', { class: 'subtle' }, '点击编辑全部字段')),
    listCard,
  ));

  async function load(q) {
    try {
      const data = await api('/api/characters?q=' + encodeURIComponent(q || ''));
      if (!ctx.alive()) return;
      const items = (data && data.items) || [];
      countLabel.textContent = items.length ? '共 ' + items.length + ' 个角色' : '';
      clear(listWrap);
      if (!items.length) {
        listWrap.appendChild(emptyNode('◉', q ? '没有找到匹配「' + q + '」的角色' : '还没有角色档案。点「＋ 新建」手动创建，或用「AI 提取」从文章里自动提取。'));
        return;
      }
      for (const c of items) {
        const summary = String(c.summary || '').replace(/\s+/g, ' ').trim();
        const badges = [];
        if (c.appearance) badges.push(h('span', { class: 'badge primary' }, '长相 ✓'));
        if (c.outfit) badges.push(h('span', { class: 'badge success' }, '服装 ✓'));
        listWrap.appendChild(h('button', { class: 'list-item', type: 'button', onclick: () => go('character', { id: c.id }) },
          h('div', { class: 'li-main' },
            h('div', { class: 'li-title' }, c.name || '未命名'),
            c.role || summary ? h('div', { class: 'li-sub' }, [c.role, summary].filter(Boolean).join(' · ')) : null,
            h('div', { class: 'li-meta' },
              c.aliases ? h('span', null, '别名：' + c.aliases) : null,
              h('span', null, formatTime(c.updated_at)),
              ...badges,
            ),
          ),
          h('span', { class: 'chev' }, '›'),
        ));
      }
    } catch (err) {
      if (!ctx.alive() || err.status === 401) return;
      clear(listWrap);
      listWrap.appendChild(h('div', { class: 'empty' }, '加载失败：' + err.message));
    }
  }

  searchInput.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => load(searchInput.value.trim()), 280);
  });
  state.viewCleanup = () => { clearTimeout(timer); };
  state.viewRefresh = () => { load(searchInput.value.trim()); };
  await load('');
}

async function openExtractSheet(ctx) {
  let articles;
  try { articles = (await api('/api/articles')).items || []; } catch (err) { if (err.status !== 401) toast('加载文章失败：' + err.message, 'error'); return; }
  if (!ctx.alive()) return;
  if (!articles.length) { toast('还没有文章，先在「文章」里写一篇吧', 'error'); return; }
  openModal((sheet, close) => {
    sheet.appendChild(h('h3', null, 'AI 提取角色'));
    const body = h('div');
    sheet.appendChild(body);
    const selected = new Set();
    const allBtn = h('button', { class: 'btn tiny', type: 'button' }, '全选');
    const hint = h('div', { class: 'hint', style: { marginTop: '8px' } }, '勾选 1 篇 = 单篇提取；勾选多篇 = 批量提取（较慢，请耐心等待）。同名/别名的已有角色会被合并更新，不会重复创建。');
    const checklist = h('div', { class: 'list', style: { marginTop: '8px' } });
    const checks = new Map();
    for (const article of articles) {
      const checkbox = h('input', { type: 'checkbox' });
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) selected.add(article.id); else selected.delete(article.id);
      });
      checks.set(article.id, checkbox);
      checklist.appendChild(h('label', { class: 'chapter-item', style: { cursor: 'pointer' } },
        checkbox,
        h('span', { class: 'ch-title' }, article.title || '未命名'),
        h('span', { class: 'subtle' }, formatTime(article.updated_at)),
      ));
    }
    allBtn.addEventListener('click', () => {
      const all = selected.size !== articles.length;
      selected.clear();
      for (const [id, cb] of checks) { cb.checked = all; if (all) selected.add(id); }
      allBtn.textContent = all ? '取消全选' : '全选';
    });
    const errorBox = h('div', { class: 'banner error', hidden: true });
    const startBtn = h('button', { class: 'btn primary', type: 'button' }, '开始提取');
    const actions = h('div', { class: 'modal-actions' },
      h('button', { class: 'btn ghost', type: 'button', onclick: () => close(null) }, '取消'),
      startBtn,
    );
    body.append(allBtn, checklist, hint, errorBox, actions);
    startBtn.addEventListener('click', async () => {
      if (!selected.size) {
        errorBox.textContent = '请至少勾选一篇文章。';
        errorBox.hidden = false;
        return;
      }
      const ids = articles.map((a) => a.id).filter((id) => selected.has(id));
      clear(body);
      body.appendChild(h('div', { class: 'loading' }, h('span', { class: 'spinner' }),
        ids.length === 1 ? 'AI 正在阅读文章并提取角色，可能需要几十秒…' : 'AI 正在批量阅读 ' + ids.length + ' 篇文章并提取角色，可能需要数分钟，请勿关闭页面…'));
      try {
        let summary;
        const extra = [];
        if (ids.length === 1) {
          const result = await api('/api/characters/extract', { method: 'POST', body: { article_id: ids[0] } });
          const saved = result.items || [];
          summary = '提取完成：涉及 ' + saved.length + ' 个角色' + (saved.length ? '（' + saved.map((c) => c.name).join('、') + '）' : '') + '。';
        } else {
          const result = await api('/api/characters/extract-batch', { method: 'POST', body: { article_ids: ids } });
          const saved = result.items || [];
          const failed = result.articles_failed || 0;
          summary = '读取 ' + (result.articles_total || ids.length) + ' 篇文章' + (failed ? '，' + failed + ' 篇失败' : '') + '；涉及 ' + saved.length + ' 个角色' + (saved.length ? '（' + saved.map((c) => c.name).join('、') + '）' : '') + '。';
          const rows = (result.articles || []).map((a) => h('div', { class: 'list-item' },
            h('div', { class: 'li-main' },
              h('div', { class: 'li-title' }, a.title || ('文章 #' + a.article_id)),
              h('div', { class: 'li-sub' }, a.error ? '失败：' + a.error : ((a.names || []).length ? '提取到：' + (a.names || []).join('、') : '没有发现新角色')),
            ),
          ));
          if (rows.length) {
            const list = h('div', { class: 'list card pad0', style: { marginTop: '10px' } });
            rows.forEach((row) => list.appendChild(row));
            extra.push(list);
          }
        }
        clear(body);
        body.append(h('div', { class: 'banner success' }, summary));
        extra.forEach((node) => body.appendChild(node));
        body.appendChild(h('div', { class: 'modal-actions' },
          h('button', { class: 'btn primary', type: 'button', onclick: () => { close(true); if (ctx.alive()) render(); } }, '完成'),
        ));
      } catch (err) {
        clear(body);
        body.append(
          h('div', { class: 'banner error' }, '提取失败：' + err.message),
          h('div', { class: 'modal-actions' }, h('button', { class: 'btn', type: 'button', onclick: () => close(null) }, '关闭')),
        );
      }
    });
  });
}

function openOrganizeSheet(ctx) {
  openModal((sheet, close) => {
    sheet.appendChild(h('h3', null, 'AI 整理角色'));
    const body = h('div');
    sheet.appendChild(body);
    const webCheck = h('input', { type: 'checkbox' });
    webCheck.checked = !(state.info && state.info.demo);
    const webLabel = h('label', { class: 'check' }, webCheck, '联网核对昵称（更准，但会调用网页搜索）');
    const hint = h('div', { class: 'hint' }, 'AI 会检查重复 / 同一人的档案，并给出合并建议；只有你点「确认合并」才会真正合并，不会自动删除。');
    const errorBox = h('div', { class: 'banner error', hidden: true });
    const startBtn = h('button', { class: 'btn primary', type: 'button' }, '开始整理');
    const actions = h('div', { class: 'modal-actions' },
      h('button', { class: 'btn ghost', type: 'button', onclick: () => close(null) }, '取消'),
      startBtn,
    );
    body.append(webLabel, hint, errorBox, actions);
    startBtn.addEventListener('click', async () => {
      clear(body);
      body.appendChild(h('div', { class: 'loading' }, h('span', { class: 'spinner' }), 'AI 正在比对角色档案，可能需要几十秒…'));
      try {
        const result = await api('/api/characters/organize', { method: 'POST', body: { use_web: webCheck.checked } });
        const groups = result.groups || [];
        clear(body);
        if (!groups.length) {
          body.append(h('div', { class: 'banner success' }, '没有发现需要合并的重复角色。'), actions);
          return;
        }
        body.appendChild(h('div', { class: 'banner' }, '发现 ' + groups.length + ' 组可能重复的角色。合并后档案会并入「保留」的那一个，关系会重新指向保留的角色。'));
        for (const group of groups) {
          const mergeNames = (group.merge_names || []).join('、') || (group.merge_ids || []).map((id) => '#' + id).join('、');
          const keepName = group.keep_name || ('#' + group.keep_id);
          const card = h('div', { class: 'card', style: { marginTop: '10px' } },
            h('div', { class: 'bold' }, '保留：' + keepName),
            h('div', { class: 'small muted', style: { marginTop: '4px' } }, '合并：' + mergeNames),
            group.reason ? h('div', { class: 'hint', style: { marginTop: '6px' } }, group.reason) : null,
          );
          const mergeBtn = h('button', { class: 'btn small danger', type: 'button', style: { marginTop: '8px' } }, '确认合并');
          mergeBtn.addEventListener('click', async () => {
            const ok = await confirmDialog('将「' + mergeNames + '」合并到「' + keepName + '」？被合并的档案会被删除，无法撤销。', { title: '确认合并', confirmText: '合并', danger: true });
            if (!ok) return;
            mergeBtn.disabled = true;
            try {
              await api('/api/characters/merge', { method: 'POST', body: { keep_id: group.keep_id, merge_ids: group.merge_ids } });
              toast('已合并');
              card.remove();
            } catch (err) {
              mergeBtn.disabled = false;
              toast('合并失败：' + err.message, 'error');
            }
          });
          card.appendChild(mergeBtn);
          body.appendChild(card);
        }
        body.appendChild(actions);
      } catch (err) {
        clear(body);
        body.append(h('div', { class: 'banner error' }, '整理失败：' + err.message), actions);
      }
    });
  });
}

/* ============================================================ 角色编辑表单 */
async function renderCharacter(view, params, ctx) {
  let info = null;
  try { info = await loadInfo(); } catch (err) { if (err.status === 401) return; }
  if (!ctx.alive()) return;
  const characterId = params.id ? Number(params.id) : null;
  let character = null;
  if (characterId !== null) {
    view.appendChild(h('div', { class: 'page' }, loadingNode('加载角色档案…')));
    try {
      character = await api('/api/characters/' + characterId);
    } catch (err) {
      if (!ctx.alive() || err.status === 401) return;
      clear(view);
      view.appendChild(h('div', { class: 'page' },
        h('div', { class: 'banner error' }, err.status === 404 ? '角色不存在或已被删除。' : '加载失败：' + err.message),
        h('button', { class: 'btn small', type: 'button', onclick: () => go('characters', {}, { replace: true }) }, '返回角色列表'),
      ));
      return;
    }
    if (!ctx.alive()) return;
    clear(view);
  }

  const FIELDS = ['name', 'aliases', 'role', 'age', 'gender', 'summary', 'appearance', 'outfit', 'personality', 'background', 'relationships', 'voice', 'catchphrases', 'notes'];
  const MAXLEN = { name: 120, aliases: 300, role: 200, age: 100, gender: 100 };
  const values = {};
  for (const key of FIELDS) values[key] = character ? String(character[key] || '') : '';
  const inputs = {};
  let dirty = false;
  let saving = false;
  const unsavedBadge = h('span', { class: 'badge warning', hidden: true }, '未保存');
  let saveBtn = null;

  function markDirty() {
    dirty = true;
    unsavedBadge.hidden = false;
  }
  function makeField(key, label, opts = {}) {
    const { multiline = false, rows = 3, hint = '', placeholder = '' } = opts;
    const input = multiline
      ? h('textarea', { class: 'textarea', rows, placeholder })
      : h('input', { class: 'input', type: 'text', placeholder, maxlength: MAXLEN[key] ? String(MAXLEN[key]) : '4000' });
    input.value = values[key] || '';
    input.addEventListener('input', () => { values[key] = input.value; markDirty(); });
    inputs[key] = input;
    return h('div', { class: 'field' },
      h('label', null, label),
      input,
      hint ? h('div', { class: 'hint' }, hint) : null,
    );
  }

  async function save() {
    if (saving) return;
    const name = inputs.name.value.trim();
    if (!name) {
      toast('请先填写角色名', 'error');
      inputs.name.focus();
      return;
    }
    saving = true;
    if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = '保存中…'; }
    const payload = {};
    for (const key of FIELDS) payload[key] = key === 'name' ? name : (inputs[key].value || '');
    try {
      if (character) {
        const updated = await api('/api/characters/' + character.id, { method: 'PATCH', body: payload });
        if (updated) character = updated;
        dirty = false;
        unsavedBadge.hidden = true;
        toast('角色已保存');
      } else {
        const created = await api('/api/characters', { method: 'POST', body: Object.assign({ source: 'manual' }, payload) });
        character = created;
        dirty = false;
        updateRouteParams({ id: created.id });
        if (!ctx.alive()) return;
        toast('角色已创建');
        render();
        return;
      }
    } catch (err) {
      toast('保存失败：' + err.message, 'error');
    } finally {
      saving = false;
      if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = '保存角色'; }
    }
  }

  async function deleteCharacter() {
    if (!character) return;
    const ok = await confirmDialog('确定删除角色「' + (inputs.name.value.trim() || '未命名') + '」吗？与它相关的关系也会一并删除。', { title: '删除角色', confirmText: '删除', danger: true });
    if (!ok) return;
    try {
      await api('/api/characters/' + character.id, { method: 'DELETE' });
      toast('角色已删除');
      go('characters', {}, { replace: true });
    } catch (err) {
      toast('删除失败：' + err.message, 'error');
    }
  }

  const outfitPanel = buildOutfitAssistant(character, inputs, markDirty, ctx, info);

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, character ? (character.name || '角色档案') : '新建角色'),
        h('div', { class: 'page-sub' }, character ? '角色 #' + character.id + ' · 更新于 ' + formatTime(character.updated_at) : '保存后才能使用 AI 服装设定'),
      ),
      h('span', { class: 'badge' }, character ? '已有角色' : '新角色'),
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '基本信息', unsavedBadge),
      makeField('name', '姓名 *', { placeholder: '角色名（必填）' }),
      makeField('aliases', '别名 / 昵称', { placeholder: '逗号分隔，如：小晞、阿晞' }),
      makeField('role', '身份 / 角色', { placeholder: '职业、身份、在故事中的位置' }),
      makeField('age', '年龄', { placeholder: '例如：22 岁' }),
      makeField('gender', '性别', { placeholder: '' }),
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '简介'),
      makeField('summary', '简介', { multiline: true, rows: 3, placeholder: '一句话或一段话概括这个角色' }),
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '长相 appearance'),
      makeField('appearance', '外貌描述', {
        multiline: true, rows: 4,
        placeholder: '五官、发型发色、瞳色、体型、气质、标志性特征…',
        hint: '「长相」与「服装设定」分开保存；写作和生图提示词都会引用它们。',
      }),
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '服装设定 outfit'),
      makeField('outfit', '服装设定', { multiline: true, rows: 5, placeholder: '常服 / 礼服 / 战斗服…颜色、材质、配饰、鞋袜…' }),
      outfitPanel,
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '性格与背景'),
      makeField('personality', '性格', { multiline: true, rows: 3, placeholder: '性格特点、说话方式、行为习惯…' }),
      makeField('background', '背景', { multiline: true, rows: 3, placeholder: '身世、经历、目标…' }),
      makeField('relationships', '关系（文字描述）', { multiline: true, rows: 2, placeholder: '与其他角色的关系概述（结构化关系在「关系网」里维护）' }),
      makeField('voice', '说话风格', { multiline: true, rows: 2, placeholder: '语气、用词、口头禅、方言…' }),
      makeField('catchphrases', '口头禅', { multiline: true, rows: 2, placeholder: '每行一句' }),
      makeField('notes', '备注', { multiline: true, rows: 2, placeholder: '其他需要记住的设定' }),
    ),
    h('div', { class: 'sticky-actions' },
      saveBtn = h('button', { class: 'btn primary grow', type: 'button' }, '保存角色'),
      character ? h('button', { class: 'btn danger', type: 'button', onclick: deleteCharacter }, '删除') : null,
      h('button', { class: 'btn ghost', type: 'button', onclick: () => goBack('characters') }, '返回'),
    ),
    h('div', { class: 'hint', style: { textAlign: 'center' } }, '修改后请点「保存角色」；手机上不会自动保存角色表单。'),
  ));
  saveBtn.addEventListener('click', save);
  state.beforeUnloadGuard = () => dirty;
  state.viewCleanup = null;
  state.viewRefresh = null;
}

function paintOutfitResult(resultBox, result, inputs, markDirty, characterId) {
  clear(resultBox);
  const textarea = h('textarea', { class: 'textarea', rows: 7 });
  textarea.value = String(result.outfit || '');
  const uncertainties = Array.isArray(result.uncertainties) ? result.uncertainties : [];
  const queries = Array.isArray(result.queries) ? result.queries : [];
  const metaBits = [];
  if (result.images) metaBits.push('参考图 ' + result.images + ' 张');
  if (queries.length) metaBits.push('联网检索：' + queries.slice(0, 3).join(' / '));
  const fillOnlyBtn = h('button', { class: 'btn small', type: 'button' }, '仅填入表单');
  const saveBtn = h('button', { class: 'btn primary small', type: 'button' }, '填入并保存');
  saveBtn.addEventListener('click', async () => {
    const value = textarea.value.trim().slice(0, 8000);
    if (!value) { toast('服装设定不能为空', 'error'); return; }
    saveBtn.disabled = true;
    try {
      await api('/api/characters/' + characterId, { method: 'PATCH', body: { outfit: value } });
      inputs.outfit.value = value;
      toast('服装设定已填入并保存到角色档案');
      fillOnlyBtn.disabled = true;
    } catch (err) {
      toast('保存失败：' + err.message, 'error');
    } finally {
      saveBtn.disabled = false;
    }
  });
  fillOnlyBtn.addEventListener('click', () => {
    const value = textarea.value.trim().slice(0, 8000);
    inputs.outfit.value = value;
    markDirty();
    toast('已填入表单，记得点底部「保存角色」');
    try { inputs.outfit.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (err) { /* ignore */ }
  });
  resultBox.append(
    h('div', { class: 'card-title', style: { marginTop: '10px' } }, h('span', { class: 'bar' }), 'AI 服装设定结果'),
    metaBits.length ? h('div', { class: 'hint', style: { marginBottom: '6px' } }, metaBits.join(' · ')) : null,
    h('div', { class: 'field' }, h('label', null, '结果（可直接修改）'), textarea),
    uncertainties.length ? h('div', { class: 'banner warn', style: { marginBottom: '8px' } }, '不确定项：' + uncertainties.join('；')) : null,
    result.image_notes ? h('div', { class: 'hint', style: { marginBottom: '8px' } }, '参考图观察备注：' + result.image_notes) : null,
    result.observed ? h('details', { class: 'tool' },
      h('summary', null, h('span', { class: 'tri' }, '▶'), '参考图观察结果'),
      h('pre', { class: 'tool-body' }, String(result.observed)),
    ) : null,
    h('div', { class: 'row', style: { marginTop: '8px' } }, saveBtn, fillOnlyBtn),
  );
}

function buildOutfitAssistant(character, inputs, markDirty, ctx, info) {
  const panel = h('div');
  if (!character) {
    panel.appendChild(h('div', { class: 'hint', style: { marginTop: '8px' } }, '保存角色后，可让 AI 根据档案设定与参考图生成服装设定。'));
    return panel;
  }
  const characterId = character.id;
  let images = [];
  const fileInput = h('input', { type: 'file', accept: 'image/*', multiple: true, hidden: true });
  const addBtn = h('button', { class: 'btn small soft', type: 'button' }, '＋ 参考图（最多 6 张）');
  addBtn.addEventListener('click', () => fileInput.click());
  const thumbs = h('div', { class: 'thumbs' });
  const thumbsHint = h('div', { class: 'hint', style: { marginTop: '6px' } }, '可上传角色立绘 / 服装参考图（JPG、PNG、WebP、GIF、BMP，单张 ≤ 20 MB；会自动压缩到长边 1600px 再上传）。');
  const webCheck = h('input', { type: 'checkbox' });
  webCheck.checked = !(info && info.demo);
  const webLabel = h('label', { class: 'check' }, webCheck, (info && info.demo) ? '联网搜集资料（演示模式会自动离线）' : '联网搜集角色资料（服装、配色、设定）');
  const hintInput = h('input', { class: 'input', type: 'text', placeholder: '补充要求（可选）：如 冬季校服、只改外套、加入雨衣…', maxlength: '300' });
  const genBtn = h('button', { class: 'btn primary small', type: 'button' }, '开始生成');
  const busyBox = h('div', { hidden: true });
  const errorBox = h('div', { class: 'banner error', hidden: true });
  const resultBox = h('div', { hidden: true });

  function paintThumbs() {
    clear(thumbs);
    images.forEach((image, index) => {
      const rm = h('button', { class: 'rm', type: 'button', title: '移除', 'aria-label': '移除参考图' }, '×');
      rm.addEventListener('click', () => { images.splice(index, 1); paintThumbs(); });
      thumbs.appendChild(h('div', { class: 'thumb' },
        h('img', { src: image.preview, alt: image.name || '参考图' }),
        rm,
      ));
    });
    addBtn.disabled = images.length >= 6;
  }
  fileInput.addEventListener('change', async () => {
    const files = Array.from(fileInput.files || []);
    fileInput.value = '';
    for (const file of files) {
      if (images.length >= 6) { toast('参考图最多 6 张', 'error'); break; }
      if (!file.type || !file.type.startsWith('image/')) { toast('请选择图片文件', 'error'); continue; }
      try {
        const prepared = await prepareImageFile(file);
        images.push({ name: file.name || ('image-' + (images.length + 1) + '.jpg'), data_base64: prepared.base64, preview: prepared.dataUrl });
      } catch (err) {
        toast('读取图片失败：' + (file.name || '') + (err && err.message ? '（' + err.message + '）' : ''), 'error');
      }
    }
    paintThumbs();
  });
  function setBusy(on) {
    busyBox.hidden = !on;
    genBtn.disabled = on;
    addBtn.disabled = on || images.length >= 6;
  }
  genBtn.addEventListener('click', async () => {
    errorBox.hidden = true;
    resultBox.hidden = true;
    setBusy(true);
    clear(busyBox);
    busyBox.appendChild(h('div', { class: 'loading inline' }, h('span', { class: 'spinner' }),
      images.length ? 'AI 正在分析参考图、检索并撰写服装设定，可能需要 1–3 分钟…' : 'AI 正在撰写服装设定，可能需要几十秒…'));
    try {
      const result = await api('/api/mobile/outfit', {
        method: 'POST',
        body: {
          character_id: characterId,
          images: images.map((img) => ({ name: img.name, data_base64: img.data_base64 })),
          use_web: webCheck.checked,
          hint: hintInput.value.trim(),
        },
      });
      if (!ctx.alive()) return;
      paintOutfitResult(resultBox, result || {}, inputs, markDirty, characterId);
      resultBox.hidden = false;
      toast('服装设定已生成');
    } catch (err) {
      errorBox.textContent = '生成失败：' + err.message;
      errorBox.hidden = false;
    } finally {
      setBusy(false);
    }
  });

  panel.append(
    h('div', { class: 'divider', style: { margin: '12px 0 10px' } }),
    h('div', { class: 'row' }, addBtn, h('span', { class: 'subtle' }, '不传参考图也可以，仅凭档案设定生成')),
    fileInput,
    thumbs,
    thumbsHint,
    h('div', { class: 'field', style: { marginTop: '10px', marginBottom: '6px' } }, webLabel),
    h('div', { class: 'field' }, h('label', null, '补充要求'), hintInput),
    h('div', { class: 'row' }, genBtn),
    busyBox,
    errorBox,
    resultBox,
  );
  return panel;
}

/* ================================================================== 注册 */
registerView('library', { tab: 'library', title: '文章库' }, renderLibrary);
registerView('article', { tab: 'library', title: '编辑文章' }, renderArticle);
registerView('chapter', { tab: 'library', title: '章节' }, renderChapter);
registerView('writing', { tab: 'writing', title: 'AI 写作' }, renderWriting);
registerView('agent', { tab: 'agent', title: 'AI 助手' }, renderAgent);
registerView('characters', { tab: 'characters', title: '角色档案' }, renderCharacters);
registerView('character', { tab: 'characters', title: '角色档案' }, renderCharacter);
