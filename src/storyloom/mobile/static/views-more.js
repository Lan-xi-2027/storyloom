/* StoryLoom 手机版 —— 更多：提示词工坊、风格模板、关系网、AI 接入设置、老福特、配对。 */

import {
  api,
  apiText,
  apiBlob,
  h,
  clear,
  toast,
  go,
  loadInfo,
  formatTime,
  confirmDialog,
  promptDialog,
  copyText,
  downloadBlob,
  state,
  registerView,
  emptyNode,
  loadingNode,
  ping,
  TOKEN_KEY,
} from './core.js';

/* ================================================================== 更多 */
async function renderMore(view, params, ctx) {
  let info = null;
  try { info = await loadInfo(); } catch (err) { if (err.status === 401) return; }
  if (!ctx.alive()) return;
  const features = (info && info.features) || {};
  const items = [
    ['prompts', '✦', '提示词工坊', '生成 / 编辑 / 导出提示词，不出图'],
    ['styles', '◈', '风格模板', '可复用的风格预设'],
    ['relations', '◎', '关系网', '角色之间的关系与 AI 识别'],
    ['lofter', '老', '老福特', '草稿箱导入与发布（由电脑浏览器执行）'],
    ['settings', '⚙', 'AI 接入设置', '服务商 / Base URL / 模型 / API Key'],
    ['pairinfo', '⌁', '配对与连接', '令牌、地址与重新配对'],
  ];
  const menu = h('div', { class: 'card pad0' });
  for (const [name, icon, title, desc] of items) {
    menu.appendChild(h('button', { class: 'menu-item', type: 'button', onclick: () => go(name, {}) },
      h('span', { class: 'mi-ico' }, icon),
      h('span', { class: 'mi-text' },
        h('div', { class: 't' }, title),
        h('div', { class: 'd' }, desc),
      ),
      h('span', { class: 'chev' }, '›'),
    ));
  }
  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'page-title' }, '更多'),
    h('div', { class: 'card' },
      h('div', { class: 'row between' },
        h('div', null,
          h('div', { class: 'bold', style: { fontSize: '16px' } }, 'StoryLoom 手机版'),
          h('div', { class: 'subtle' }, 'v' + (info ? info.version : '?') + ' · 与电脑端共用同一份数据'),
        ),
        info && info.demo ? h('span', { class: 'badge warning' }, '演示模式') : h('span', { class: 'badge success' }, '已连接'),
      ),
      info ? h('div', { class: 'kv', style: { marginTop: '10px' } },
        h('dt', null, '当前模型'), h('dd', null, (info.provider || '') + (info.model ? ' / ' + info.model : '')),
        h('dt', null, 'AI 接入'), h('dd', null, info.llm && info.llm.demo ? '离线演示' : '已配置'),
        h('dt', null, '老福特'), h('dd', null, features.lofter ? '可用（由电脑端浏览器执行）' : '当前不可用'),
      ) : null,
    ),
    h('div', { class: 'section-label' }, '功能'),
    menu,
    h('div', { class: 'banner' }, '手机版不提供生图、本地生图与图片库；提示词工坊只写提示词，AI 助手的生图类工具已禁用。'),
  ));
}

/* ============================================================ 提示词工坊 */
async function renderPrompts(view, params, ctx) {
  let styles = [];
  let articles = [];
  try {
    styles = (await api('/api/promptlab/styles')).items || [];
  } catch (err) {
    if (err.status === 401) return;
    toast('加载风格失败：' + err.message, 'error');
  }
  if (!ctx.alive()) return;
  try { articles = (await api('/api/articles')).items || []; } catch (err) { /* 仅用于带入文章 */ }
  if (!ctx.alive()) return;

  let articleId = null;
  let currentRun = null;

  const styleSelect = h('select', { class: 'input' },
    ...styles.map((s) => h('option', { value: s.id }, (s.name || s.id) + ' / ' + (s.name_en || ''))),
  );
  const articleSelect = h('select', { class: 'input' },
    h('option', { value: '' }, '不带入文章（使用下方文本）'),
    ...articles.map((a) => h('option', { value: String(a.id) }, a.title || '未命名')),
  );
  const sourceInput = h('textarea', { class: 'textarea tall', placeholder: '粘贴需要配图提示词的小说片段 / 场景描述…', 'aria-label': '来源文本' });
  const countInput = h('input', { class: 'input', type: 'number', min: '1', max: '12', value: '3', inputmode: 'numeric', 'aria-label': '场景数量' });
  const sizeSelect = h('select', { class: 'input' },
    h('option', { value: '1024x1024' }, '1024 × 1024（方形）'),
    h('option', { value: '832x1216' }, '832 × 1216（竖版）'),
    h('option', { value: '1216x832' }, '1216 × 832（横版）'),
  );
  const resultArea = h('div');
  const historyWrap = h('div', { class: 'list' });
  const historyCard = h('div', { class: 'card pad0' }, historyWrap);
  const generateBtn = h('button', { class: 'btn primary block', type: 'button' }, '生成提示词');
  const busy = h('div', { class: 'loading', hidden: true }, h('span', { class: 'spinner' }), '正在生成提示词，可能需要几十秒，请勿关闭页面…');
  let generating = false;
  let historyLoading = false;

  articleSelect.addEventListener('change', async () => {
    const id = articleSelect.value ? Number(articleSelect.value) : null;
    articleId = id;
    if (!id) return;
    try {
      const article = await api('/api/articles/' + id);
      if (!ctx.alive()) return;
      sourceInput.value = article.content || '';
      toast('已带入《' + (article.title || '未命名') + '》正文');
    } catch (err) {
      if (err.status !== 401) toast('带入失败：' + err.message, 'error');
    }
  });

  function renderRun(run) {
    currentRun = run;
    clear(resultArea);
    if (!run) return;
    const items = run.items || [];
    const card = h('div', { class: 'card' },
      h('div', { class: 'row between top' },
        h('div', null,
          h('div', { class: 'card-title', style: { margin: '0' } }, h('span', { class: 'bar' }), '本次结果 · #' + run.id),
          h('div', { class: 'hint' }, '风格：' + (run.style_name || run.style_id || '') + ' · ' + (run.scene_count || items.length) + ' 个场景 · ' + run.width + '×' + run.height),
        ),
        h('span', { class: 'badge primary' }, '仅提示词，不出图'),
      ),
      h('div', { class: 'divider', style: { margin: '10px 0' } }),
    );
    if (!items.length) {
      card.appendChild(h('div', { class: 'empty' }, '这次没有返回场景提示词，请调整来源文本或风格后重试。'));
    }
    const FIELDS = [
      ['positive_en', '正面提示词（英文）', 'textarea', 3],
      ['negative_en', '负面提示词（英文）', 'textarea', 2],
      ['style_en', '风格提示词（英文）', 'textarea', 2],
      ['positive_zh', '正面提示词（中文对照）', 'textarea', 3],
      ['negative_zh', '负面提示词（中文对照）', 'textarea', 2],
      ['style_zh', '风格提示词（中文对照）', 'textarea', 2],
      ['notes', '备注', 'input', 1],
    ];
    for (const item of items) {
      const itemCard = h('div', { class: 'card', style: { background: 'var(--surface-2)', boxShadow: 'none' } });
      itemCard.appendChild(h('div', { class: 'row between' },
        h('div', { class: 'bold' }, '场景 ' + (item.scene_index || '')),
        item.token_warning ? h('span', { class: 'badge warning' }, '提示词偏长') : null,
      ));
      if (item.source_quote) {
        itemCard.appendChild(h('div', { class: 'hint', style: { marginTop: '4px', fontStyle: 'italic' } }, '原文：' + item.source_quote));
      }
      const editors = {};
      for (const [key, label, type, rows] of FIELDS) {
        const input = type === 'textarea'
          ? h('textarea', { class: 'textarea', rows })
          : h('input', { class: 'input', type: 'text' });
        input.value = item[key] || '';
        editors[key] = input;
        itemCard.appendChild(h('div', { class: 'field', style: { marginTop: '8px', marginBottom: '0' } },
          h('label', null, label),
          input,
        ));
      }
      const saved = h('span', { class: 'subtle' }, '');
      const saveBtn = h('button', { class: 'btn small primary', type: 'button' }, '保存本场景');
      saveBtn.addEventListener('click', async () => {
        saveBtn.disabled = true;
        try {
          const payload = {};
          for (const [key] of FIELDS) payload[key] = editors[key].value;
          const updated = await api('/api/promptlab/items/' + item.id, { method: 'PATCH', body: payload });
          if (updated) {
            Object.assign(item, updated);
            saved.textContent = '已保存 ' + formatTime(new Date().toISOString());
          }
          toast('场景 ' + (item.scene_index || '') + ' 已保存');
        } catch (err) {
          if (err.status !== 401) toast('保存失败：' + err.message, 'error');
        } finally {
          saveBtn.disabled = false;
        }
      });
      itemCard.appendChild(h('div', { class: 'row', style: { marginTop: '10px' } }, saveBtn, saved));
      card.appendChild(itemCard);
    }

    const fmtSelect = h('select', { class: 'input', style: { width: 'auto', minWidth: '92px' } },
      h('option', { value: 'json' }, 'JSON'),
      h('option', { value: 'csv' }, 'CSV'),
      h('option', { value: 'txt' }, 'TXT'),
    );
    const englishCheck = h('input', { type: 'checkbox' });
    const copyBtn = h('button', { class: 'btn small', type: 'button' }, '复制导出内容');
    const dlBtn = h('button', { class: 'btn small', type: 'button' }, '下载文件');
    const exportUrl = () => '/api/promptlab/runs/' + run.id + '/export?format=' + encodeURIComponent(fmtSelect.value) + '&english_only=' + (englishCheck.checked ? 'true' : 'false');
    copyBtn.addEventListener('click', async () => {
      try {
        const text = await apiText(exportUrl());
        const ok = await copyText(text);
        toast(ok ? '已复制到剪贴板' : '已显示导出内容，请长按复制');
      } catch (err) {
        if (err.status !== 401) toast('导出失败：' + err.message, 'error');
      }
    });
    dlBtn.addEventListener('click', async () => {
      try {
        const blob = await apiBlob(exportUrl());
        downloadBlob(blob, 'prompt-run-' + run.id + '.' + fmtSelect.value);
        toast('已开始下载');
      } catch (err) {
        if (err.status !== 401) toast('下载失败：' + err.message, 'error');
      }
    });
    card.appendChild(h('div', { class: 'card-title', style: { marginTop: '12px' } }, h('span', { class: 'bar' }), '导出'));
    card.appendChild(h('div', { class: 'row' }, fmtSelect, h('label', { class: 'check' }, englishCheck, '仅英文'), copyBtn, dlBtn));
    card.appendChild(h('div', { class: 'hint', style: { marginTop: '6px' } }, '导出只包含提示词文本（中文对照可选），不包含图片。'));
    resultArea.appendChild(card);
    try { resultArea.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (err) { /* ignore */ }
  }

  async function loadHistory() {
    if (historyLoading) return;
    historyLoading = true;
    try {
      const data = await api('/api/promptlab/runs');
      if (!ctx.alive()) return;
      const runs = data.items || [];
      clear(historyWrap);
      if (!runs.length) {
        historyWrap.appendChild(h('div', { class: 'empty' }, '还没有历史记录。'));
        return;
      }
      for (const run of runs) {
        historyWrap.appendChild(h('button', {
          class: 'list-item', type: 'button',
          onclick: async () => {
            try {
              const full = await api('/api/promptlab/runs/' + run.id);
              if (ctx.alive()) renderRun(full);
            } catch (err) {
              if (err.status !== 401) toast('加载失败：' + err.message, 'error');
            }
          },
        },
          h('div', { class: 'li-main' },
            h('div', { class: 'li-title' }, '#' + run.id + ' · ' + (run.style_name || run.style_id || '未命名风格')),
            h('div', { class: 'li-meta' },
              h('span', null, formatTime(run.created_at)),
              h('span', null, (run.scene_count || 0) + ' 场景'),
              h('span', null, run.width + '×' + run.height),
            ),
          ),
          h('span', { class: 'chev' }, '›'),
        ));
      }
    } catch (err) {
      if (err.status !== 401) {
        clear(historyWrap);
        historyWrap.appendChild(h('div', { class: 'empty' }, '加载历史失败：' + err.message));
      }
    } finally {
      historyLoading = false;
    }
  }

  async function generate() {
    if (generating) return;
    const source = sourceInput.value.trim();
    if (!source) { toast('请先输入来源文本，或从文章带入', 'error'); sourceInput.focus(); return; }
    if (!styleSelect.value) { toast('请先选择风格模板', 'error'); return; }
    let count = parseInt(countInput.value, 10);
    if (!Number.isFinite(count)) count = 3;
    count = Math.min(12, Math.max(1, count));
    countInput.value = String(count);
    const [width, height] = sizeSelect.value.split('x').map((v) => parseInt(v, 10));
    generating = true;
    generateBtn.disabled = true;
    busy.hidden = false;
    try {
      const run = await api('/api/promptlab/generate', {
        method: 'POST',
        body: {
          source,
          style_id: styleSelect.value,
          scene_count: count,
          width,
          height,
          create_image: false,
          article_id: articleId || undefined,
        },
      });
      if (!ctx.alive()) return;
      renderRun(run);
      toast('提示词已生成（未生成图片）');
      loadHistory();
    } catch (err) {
      if (err.status === 401) return;
      toast('生成失败：' + err.message, 'error');
    } finally {
      generating = false;
      generateBtn.disabled = false;
      busy.hidden = true;
    }
  }
  generateBtn.addEventListener('click', generate);

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, '提示词工坊'),
        h('div', { class: 'page-sub' }, '把正文变成配图提示词（英文 + 中文对照），只写提示词，不生成图片'),
      ),
      h('span', { class: 'badge primary' }, '不出图'),
    ),
    h('div', { class: 'banner' }, '手机版已关闭生图：这里只生成、编辑、导出提示词，没有「生成图片」按钮；提示词可复制到电脑或其他工具里使用。'),
    h('div', { class: 'card' },
      h('div', { class: 'field' }, h('label', null, '从文章带入（可选）'), articleSelect),
      h('div', { class: 'field' }, h('label', null, '来源文本 *'), sourceInput),
      h('div', { class: 'field' }, h('label', null, '风格模板'), styleSelect),
      h('div', { class: 'row' },
        h('div', { class: 'grow' }, h('div', { class: 'field' }, h('label', null, '场景数量（1–12）'), countInput)),
        h('div', { class: 'grow' }, h('div', { class: 'field' }, h('label', null, '画幅（保留设置，不出图）'), sizeSelect)),
      ),
      generateBtn,
      busy,
    ),
    resultArea,
    h('div', { class: 'section-label' }, '历史记录'),
    historyCard,
  ));

  await loadHistory();
}

/* ================================================================== 风格模板 */
async function renderStyles(view, params, ctx) {
  const listWrap = h('div', { class: 'list' });
  const listCard = h('div', { class: 'card pad0' }, listWrap);
  const formWrap = h('div', { class: 'card', hidden: true });
  const newBtn = h('button', { class: 'btn primary small', type: 'button' }, '＋ 新建模板');
  const importInput = h('input', { type: 'file', accept: '.yaml,.yml,.json', hidden: true });
  const importBtn = h('button', { class: 'btn small', type: 'button' }, '导入模板');
  let styles = [];

  function openForm(style) {
    clear(formWrap);
    formWrap.hidden = false;
    formWrap.appendChild(h('div', { class: 'card-title' }, h('span', { class: 'bar' }), style ? '编辑模板' : '新建模板'));
    const STYLE_FIELDS = [
      ['id', 'ID（小写字母、数字、连字符，如 my-style）', 'input'],
      ['name', '名称（中文）', 'input'],
      ['name_en', '英文名称', 'input'],
      ['description', '描述', 'input'],
      ['style', '风格提示词（style）', 'textarea'],
      ['positive', '通用正面提示词（positive）', 'textarea'],
      ['negative', '通用负面提示词（negative）', 'textarea'],
      ['notes', '备注（notes）', 'textarea'],
    ];
    const fields = {};
    for (const [key, label, type] of STYLE_FIELDS) {
      const input = type === 'textarea'
        ? h('textarea', { class: 'textarea', rows: key === 'notes' ? 2 : 3 })
        : h('input', { class: 'input', type: 'text' });
      input.value = (style && style[key]) || '';
      if (key === 'positive') input.placeholder = '例如：masterpiece, best quality, cinematic lighting';
      if (key === 'negative') input.placeholder = '例如：low quality, blurry, extra fingers';
      if (key === 'style') input.placeholder = '该风格的固定英文提示词片段';
      fields[key] = input;
      formWrap.appendChild(h('div', { class: 'field' }, h('label', null, label), input));
    }
    const saveBtn = h('button', { class: 'btn primary small', type: 'button' }, '保存模板');
    saveBtn.addEventListener('click', async () => {
      const payload = {};
      for (const [key] of STYLE_FIELDS) payload[key] = fields[key].value;
      payload.id = payload.id.trim();
      if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(payload.id)) {
        toast('ID 只能用小写字母、数字和连字符，且以字母或数字开头（最长 64 位）', 'error');
        fields.id.focus();
        return;
      }
      if (!payload.name.trim() || !payload.name_en.trim()) {
        toast('请填写名称和英文名称', 'error');
        return;
      }
      saveBtn.disabled = true;
      try {
        await api('/api/promptlab/styles', { method: 'POST', body: payload });
        toast('模板已保存');
        clear(formWrap);
        formWrap.hidden = true;
        await load();
      } catch (err) {
        if (err.status !== 401) toast('保存失败：' + err.message, 'error');
      } finally {
        saveBtn.disabled = false;
      }
    });
    formWrap.appendChild(h('div', { class: 'row', style: { marginTop: '6px' } },
      saveBtn,
      h('button', { class: 'btn small ghost', type: 'button', onclick: () => { clear(formWrap); formWrap.hidden = true; } }, '取消'),
    ));
    if (style) {
      const exportRow = h('div', { class: 'row', style: { marginTop: '8px' } });
      for (const fmt of ['yaml', 'json']) {
        const button = h('button', { class: 'btn tiny', type: 'button' }, '导出 ' + fmt.toUpperCase());
        button.addEventListener('click', async () => {
          try {
            const blob = await apiBlob('/api/promptlab/styles/' + encodeURIComponent(style.id) + '/export?format=' + fmt);
            downloadBlob(blob, style.id + '.' + fmt);
            toast('已开始下载');
          } catch (err) {
            if (err.status !== 401) toast('导出失败：' + err.message, 'error');
          }
        });
        exportRow.appendChild(button);
      }
      formWrap.appendChild(exportRow);
    }
    try { formWrap.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (err) { /* ignore */ }
  }

  async function load() {
    try {
      const data = await api('/api/promptlab/styles');
      if (!ctx.alive()) return;
      styles = data.items || [];
      clear(listWrap);
      if (!styles.length) {
        listWrap.appendChild(emptyNode('◈', '还没有风格模板。点「＋ 新建模板」创建一个。'));
        return;
      }
      for (const style of styles) {
        const row = h('div', { class: 'list-item', style: { cursor: 'default' } },
          h('div', { class: 'li-main', role: 'button', tabindex: '0' },
            h('div', { class: 'li-title' }, (style.name || style.id) + (style.name_en ? ' / ' + style.name_en : '')),
            h('div', { class: 'li-sub' }, style.description || ''),
            h('div', { class: 'li-meta' }, h('span', { class: 'badge' }, style.id)),
          ),
          h('button', { class: 'icon-btn', type: 'button', title: '编辑' }, '编辑'),
          h('button', { class: 'icon-btn danger', type: 'button', title: '删除' }, '删除'),
        );
        const main = row.querySelector('.li-main');
        main.addEventListener('click', () => openForm(style));
        const buttons = row.querySelectorAll('button');
        buttons[0].addEventListener('click', () => openForm(style));
        buttons[1].addEventListener('click', async () => {
          const ok = await confirmDialog('确定删除风格模板「' + (style.name || style.id) + '」吗？内置风格不能删除。', { title: '删除模板', confirmText: '删除', danger: true });
          if (!ok) return;
          try {
            await api('/api/promptlab/styles/' + encodeURIComponent(style.id), { method: 'DELETE' });
            toast('已删除');
            await load();
          } catch (err) {
            if (err.status !== 401) toast('删除失败：' + err.message, 'error');
          }
        });
        listWrap.appendChild(row);
      }
    } catch (err) {
      if (err.status === 401) return;
      clear(listWrap);
      listWrap.appendChild(h('div', { class: 'empty' }, '加载失败：' + err.message));
    }
  }

  newBtn.addEventListener('click', () => openForm(null));
  importBtn.addEventListener('click', () => importInput.click());
  importInput.addEventListener('change', async () => {
    const file = importInput.files && importInput.files[0];
    importInput.value = '';
    if (!file) return;
    const form = new FormData();
    form.append('file', file, file.name);
    importBtn.disabled = true;
    try {
      await api('/api/promptlab/styles/import', { method: 'POST', formData: form });
      toast('模板已导入');
      await load();
    } catch (err) {
      if (err.status !== 401) toast('导入失败：' + err.message, 'error');
    } finally {
      importBtn.disabled = false;
    }
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, '风格模板'),
        h('div', { class: 'page-sub' }, '提示词工坊使用的可复用风格预设（YAML / JSON 导入导出）'),
      ),
      h('div', { class: 'row' }, newBtn, importBtn),
    ),
    importInput,
    formWrap,
    listCard,
  ));
  await load();
}

/* ================================================================== 关系网 */
async function renderRelations(view, params, ctx) {
  let characters = [];
  let relations = [];
  try {
    characters = (await api('/api/characters')).items || [];
  } catch (err) {
    if (err.status === 401) return;
    toast('加载角色失败：' + err.message, 'error');
  }
  if (!ctx.alive()) return;
  const listWrap = h('div', { class: 'list' });
  const listCard = h('div', { class: 'card pad0' }, listWrap);
  const countLabel = h('span', { class: 'subtle' });

  const fromSelect = h('select', { class: 'input' },
    h('option', { value: '' }, '选择源角色（关系从谁出发）'),
    ...characters.map((c) => h('option', { value: String(c.id) }, c.name || ('#' + c.id))),
  );
  const toSelect = h('select', { class: 'input' },
    h('option', { value: '' }, '选择目标角色'),
    ...characters.map((c) => h('option', { value: String(c.id) }, c.name || ('#' + c.id))),
  );
  const labelInput = h('input', { class: 'input', type: 'text', placeholder: '关系标签，如：双胞胎妹妹、师父、宿敌', maxlength: '60' });
  const detailInput = h('input', { class: 'input', type: 'text', placeholder: '说明（可选）', maxlength: '500' });
  const addBtn = h('button', { class: 'btn primary small', type: 'button' }, '添加关系');
  const extractBtn = h('button', { class: 'btn soft small', type: 'button' }, 'AI 识别关系');
  const extractNote = h('div', { class: 'loading inline', hidden: true }, h('span', { class: 'spinner' }), 'AI 正在读取角色档案并整理关系，可能需要几十秒…');

  addBtn.addEventListener('click', async () => {
    const sourceId = fromSelect.value ? Number(fromSelect.value) : null;
    const targetId = toSelect.value ? Number(toSelect.value) : null;
    if (!sourceId || !targetId) { toast('请选择源角色和目标角色', 'error'); return; }
    if (sourceId === targetId) { toast('源角色和目标角色不能是同一个', 'error'); return; }
    const label = labelInput.value.trim();
    if (!label) { toast('请填写关系标签', 'error'); labelInput.focus(); return; }
    addBtn.disabled = true;
    try {
      await api('/api/characters/relations', { method: 'POST', body: { source_id: sourceId, target_id: targetId, label, detail: detailInput.value.trim() } });
      labelInput.value = '';
      detailInput.value = '';
      toast('关系已添加');
      await load();
    } catch (err) {
      if (err.status !== 401) toast('添加失败：' + err.message, 'error');
    } finally {
      addBtn.disabled = false;
    }
  });

  extractBtn.addEventListener('click', async () => {
    if (characters.length < 2) { toast('至少需要两个角色才能识别关系', 'error'); return; }
    extractBtn.disabled = true;
    extractNote.hidden = false;
    try {
      const res = await api('/api/characters/relations/extract', { method: 'POST' });
      if (!ctx.alive()) return;
      toast('AI 识别完成：新增 ' + (res.added || 0) + ' 条，跳过 ' + (res.skipped || 0) + ' 条（已替换旧的 AI 关系）');
      await load();
    } catch (err) {
      if (err.status !== 401) toast('AI 识别失败：' + err.message, 'error');
    } finally {
      extractBtn.disabled = false;
      extractNote.hidden = true;
    }
  });

  function paint() {
    clear(listWrap);
    countLabel.textContent = relations.length ? '共 ' + relations.length + ' 条关系' : '';
    if (!relations.length) {
      listWrap.appendChild(emptyNode('◎', '还没有关系。可以在上面手动添加，或点「AI 识别关系」让 AI 根据角色档案自动整理。'));
      return;
    }
    for (const rel of relations) {
      const sourceName = rel.source_name || ('#' + rel.source_id);
      const targetName = rel.target_name || ('#' + rel.target_id);
      const row = h('div', { class: 'list-item', style: { cursor: 'default' } },
        h('div', { class: 'li-main' },
          h('div', { class: 'li-title' }, sourceName + ' → ' + targetName),
          h('div', { class: 'li-sub' }, '「' + (rel.label || '') + '」' + (rel.detail ? ' · ' + rel.detail : '')),
          h('div', { class: 'li-meta' }, h('span', { class: 'badge ' + (rel.source === 'ai' ? 'primary' : '') }, rel.source === 'ai' ? 'AI 识别' : '手动')),
        ),
        h('button', { class: 'icon-btn', type: 'button', title: '编辑' }, '编辑'),
        h('button', { class: 'icon-btn danger', type: 'button', title: '删除' }, '删除'),
      );
      const buttons = row.querySelectorAll('button');
      buttons[0].addEventListener('click', async () => {
        const label = await promptDialog('修改关系', { label: '关系标签', value: rel.label || '', confirmText: '下一步' });
        if (label === null) return;
        const detail = await promptDialog('修改关系', { label: '说明（可留空）', value: rel.detail || '', confirmText: '保存', allowEmpty: true });
        if (detail === null) return;
        try {
          await api('/api/characters/relations/' + rel.id, { method: 'PATCH', body: { label: label.trim(), detail: detail.trim() } });
          toast('关系已更新');
          await load();
        } catch (err) {
          if (err.status !== 401) toast('修改失败：' + err.message, 'error');
        }
      });
      buttons[1].addEventListener('click', async () => {
        const ok = await confirmDialog('确定删除「' + sourceName + ' → ' + targetName + '：' + (rel.label || '') + '」吗？', { title: '删除关系', confirmText: '删除', danger: true });
        if (!ok) return;
        try {
          await api('/api/characters/relations/' + rel.id, { method: 'DELETE' });
          toast('关系已删除');
          await load();
        } catch (err) {
          if (err.status !== 401) toast('删除失败：' + err.message, 'error');
        }
      });
      listWrap.appendChild(row);
    }
  }

  async function load() {
    try {
      const data = await api('/api/characters/relations');
      if (!ctx.alive()) return;
      relations = data.items || [];
      paint();
    } catch (err) {
      if (err.status !== 401) toast('加载关系失败：' + err.message, 'error');
    }
  }

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'row between top' },
      h('div', null,
        h('div', { class: 'page-title' }, '关系网'),
        h('div', { class: 'page-sub' }, '角色之间的有向关系；可手动维护，也可让 AI 识别'),
      ),
      extractBtn,
    ),
    extractNote,
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '添加关系'),
      h('div', { class: 'field' }, h('label', null, '源角色'), fromSelect),
      h('div', { class: 'field' }, h('label', null, '目标角色'), toSelect),
      h('div', { class: 'field' }, h('label', null, '关系标签 *'), labelInput),
      h('div', { class: 'field' }, h('label', null, '说明'), detailInput),
      addBtn,
    ),
    h('div', { class: 'row between' }, countLabel, h('span', { class: 'subtle' }, 'AI 识别会替换旧的 AI 关系，保留手动关系')),
    listCard,
  ));
  state.viewRefresh = () => { load(); };
  await load();
}

/* ============================================================ AI 接入设置 */
async function renderSettings(view, params, ctx) {
  let data;
  try {
    data = await api('/api/mobile/llm');
  } catch (err) {
    if (err.status === 401) return;
    clear(view);
    view.appendChild(h('div', { class: 'page' }, h('div', { class: 'banner error' }, '加载设置失败：' + err.message)));
    return;
  }
  if (!ctx.alive()) return;
  const llm = data.llm || {};
  const presets = data.presets || [];
  const providers = data.providers || ['openai_compatible', 'anthropic', 'demo'];
  const labelOf = (entry) => {
    const label = entry.label || {};
    const base = label.zh || label.en || entry.key;
    if (entry.category === 'local') return base + ' · 本地';
    if (entry.category === 'custom') return base + ' · 自定义';
    return base;
  };
  const presetSelect = h('select', { class: 'input' },
    ...presets.map((p) => h('option', { value: p.key, selected: p.key === llm.preset }, labelOf(p))),
  );
  if (llm.preset && !presets.some((p) => p.key === llm.preset)) {
    presetSelect.appendChild(h('option', { value: llm.preset, selected: true }, llm.preset));
  }
  presetSelect.value = llm.preset || 'custom';
  const providerSelect = h('select', { class: 'input' },
    ...providers.map((p) => h('option', { value: p, selected: p === llm.provider }, p + (p === 'demo' ? '（离线演示）' : ''))),
  );
  providerSelect.value = llm.provider || 'openai_compatible';
  const baseUrlInput = h('input', { class: 'input', type: 'text', placeholder: '例如 api.deepseek.com（未写协议会自动补全）', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false' });
  baseUrlInput.value = llm.base_url || '';
  const chatPathInput = h('input', { class: 'input', type: 'text', placeholder: '默认 /v1/chat/completions', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false' });
  chatPathInput.value = llm.chat_path || '';
  const modelInput = h('input', { class: 'input', type: 'text', placeholder: '模型名，如 deepseek-chat', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false' });
  modelInput.value = llm.model || '';
  const modelChips = h('div', { class: 'chips', style: { marginTop: '8px' } });
  const keyInput = h('input', { class: 'input', type: 'password', placeholder: llm.api_key_configured ? '已保存密钥（留空表示不改）' : '输入 API Key', autocomplete: 'new-password', autocapitalize: 'off', spellcheck: 'false' });
  let keyConfigured = !!llm.api_key_configured;
  const keyStatus = h('span', { class: 'badge ' + (keyConfigured ? 'success' : 'warning') }, keyConfigured ? '已保存 API Key' : '未保存 API Key');
  const resultBox = h('div');
  const testBtn = h('button', { class: 'btn small', type: 'button' }, '测试连接');
  const modelsBtn = h('button', { class: 'btn small', type: 'button' }, '拉取模型列表');
  const saveBtn = h('button', { class: 'btn primary small', type: 'button' }, '保存设置');
  let busy = false;

  function payload() {
    let baseUrl = baseUrlInput.value.trim();
    if (baseUrl && !/^[a-z][a-z0-9+.-]*:\/\//i.test(baseUrl)) {
      const local = /^(localhost|127\.|192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(baseUrl);
      baseUrl = (local ? 'http' : 'https') + '://' + baseUrl;
    }
    const body = {
      provider: providerSelect.value,
      preset: presetSelect.value,
      base_url: baseUrl,
      chat_path: chatPathInput.value.trim(),
      model: modelInput.value.trim(),
    };
    if (keyInput.value) body.api_key = keyInput.value;
    return body;
  }
  function showResult(kind, text) {
    clear(resultBox);
    resultBox.appendChild(h('div', { class: 'banner ' + (kind === 'ok' ? 'success' : (kind === 'error' ? 'error' : 'warn')), style: { marginTop: '10px' } }, text));
  }
  function setBusy(on) {
    busy = on;
    testBtn.disabled = on;
    modelsBtn.disabled = on;
    saveBtn.disabled = on;
  }

  presetSelect.addEventListener('change', () => {
    const entry = presets.find((p) => p.key === presetSelect.value);
    if (!entry) return;
    providerSelect.value = entry.provider || 'openai_compatible';
    baseUrlInput.value = entry.base_url || '';
    chatPathInput.value = entry.chat_path || '';
    clear(modelChips);
    if (Array.isArray(entry.suggested_models) && entry.suggested_models.length) {
      for (const model of entry.suggested_models) {
        const chip = h('button', { class: 'chip', type: 'button' }, model);
        chip.addEventListener('click', () => { modelInput.value = model; });
        modelChips.appendChild(chip);
      }
      if (!modelInput.value.trim() || !entry.suggested_models.includes(modelInput.value.trim())) {
        modelInput.value = entry.suggested_models[0];
      }
    }
    showResult('info', '已切换到预设「' + labelOf(entry) + '」，请补全 API Key 后点「保存设置」。');
  });

  testBtn.addEventListener('click', async () => {
    if (busy) return;
    setBusy(true);
    showResult('info', '正在测试连接…');
    try {
      const res = await api('/api/mobile/llm/test', { method: 'POST', body: payload() });
      showResult('ok', '连接成功 ✓ · ' + (res.provider || '') + (res.model ? ' / ' + res.model : ''));
    } catch (err) {
      if (err.status !== 401) showResult('error', '连接失败：' + err.message);
    } finally {
      setBusy(false);
    }
  });

  modelsBtn.addEventListener('click', async () => {
    if (busy) return;
    setBusy(true);
    showResult('info', '正在拉取模型列表…');
    try {
      const res = await api('/api/mobile/llm/models', { method: 'POST', body: payload() });
      const models = Array.isArray(res.models) ? res.models : [];
      clear(modelChips);
      if (!models.length) {
        showResult('warn', '服务商没有返回模型列表，请手动填写模型名。');
      } else {
        for (const model of models.slice(0, 80)) {
          const chip = h('button', { class: 'chip', type: 'button' }, model);
          chip.addEventListener('click', () => { modelInput.value = model; });
          modelChips.appendChild(chip);
        }
        showResult('ok', '找到 ' + models.length + ' 个模型' + (models.length > 80 ? '（只显示前 80 个）' : '') + '，点击下方模型名即可填入。');
        if (!modelInput.value.trim()) modelInput.value = models[0];
      }
    } catch (err) {
      if (err.status !== 401) showResult('error', '拉取模型失败：' + err.message);
    } finally {
      setBusy(false);
    }
  });

  saveBtn.addEventListener('click', async () => {
    if (busy) return;
    setBusy(true);
    try {
      const res = await api('/api/mobile/llm', { method: 'POST', body: payload() });
      const updated = (res && res.llm) || {};
      keyConfigured = !!updated.api_key_configured;
      keyStatus.textContent = keyConfigured ? '已保存 API Key' : '未保存 API Key';
      keyStatus.className = 'badge ' + (keyConfigured ? 'success' : 'warning');
      keyInput.value = '';
      keyInput.placeholder = keyConfigured ? '已保存密钥（留空表示不改）' : '输入 API Key';
      showResult('ok', '已保存并立即生效' + (res && res.saved_key ? '（API Key 已写入电脑端凭据库）' : ''));
      toast('设置已保存');
      state.info = null;
    } catch (err) {
      if (err.status !== 401) showResult('error', '保存失败：' + err.message);
    } finally {
      setBusy(false);
    }
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'page-title' }, 'AI 接入设置'),
    h('div', { class: 'card' },
      h('div', { class: 'row between' },
        h('div', null,
          h('div', { class: 'bold' }, (llm.provider || '') + (llm.model ? ' / ' + llm.model : '')),
          h('div', { class: 'subtle' }, '服务商预设：' + (llm.preset || '') + ' · 当前会话立即生效'),
        ),
        keyStatus,
      ),
      llm.demo ? h('div', { class: 'banner warn', style: { marginTop: '10px' } }, '当前是演示模式：保存真实 API 后仍保持演示数据；如需联网检索等云端能力，请到电脑端设置里退出演示模式。') : null,
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '接入 LLM API'),
      h('div', { class: 'field' }, h('label', null, '服务商预设'), presetSelect),
      h('div', { class: 'field' }, h('label', null, 'Provider（接口类型）'), providerSelect),
      h('div', { class: 'field' }, h('label', null, 'Base URL'), baseUrlInput, h('div', { class: 'hint' }, 'OpenAI 兼容接口填到 /v1 之前，例如 api.deepseek.com；本地 Ollama 可填 127.0.0.1:11434。协议头可省略，会自动补全。')),
      h('div', { class: 'field' }, h('label', null, 'Chat Path（高级，可留空）'), chatPathInput, h('div', { class: 'hint' }, '留空使用默认：OpenAI 兼容为 /v1/chat/completions；Anthropic 走官方路径。')),
      h('div', { class: 'field' }, h('label', null, '模型'), modelInput, modelChips),
      h('div', { class: 'field' }, h('label', null, 'API Key（不会回显，只显示是否已保存）'), keyInput, h('div', { class: 'hint' }, '留空表示保持已保存的密钥不变；密钥写入电脑端凭据库（Windows DPAPI 加密），不会显示在手机页面上。')),
      resultBox,
      h('div', { class: 'row', style: { marginTop: '12px' } }, testBtn, modelsBtn, saveBtn),
    ),
    h('div', { class: 'banner' }, '手机端只提供 LLM 接入设置，不提供任何生图设置；保存后电脑端相关页面会自动刷新。'),
  ));
}

/* ================================================================== 老福特 */
async function renderLofter(view, params, ctx) {
  let pollTimer = null;
  let loginPolls = 0;
  let drafts = [];
  const selectedDrafts = new Map();
  let importing = false;
  let loadingDrafts = false;
  let publishing = false;
  let publishArticles = [];

  const statusCard = h('div', { class: 'card' });
  const draftsBody = h('div');
  const importResultBox = h('div');
  const refreshDraftsBtn = h('button', { class: 'btn small soft', type: 'button' }, '刷新草稿箱');
  const draftsCard = h('div', { class: 'card' },
    h('div', { class: 'row between' },
      h('div', { class: 'card-title', style: { margin: '0' } }, h('span', { class: 'bar' }), '老福特草稿箱'),
      refreshDraftsBtn,
    ),
    h('div', { class: 'hint', style: { marginTop: '6px' } }, '草稿由电脑端浏览器抓取；导入后会在文章库生成 / 更新文章（自动跳过未改动的草稿）。'),
    draftsBody,
    importResultBox,
  );
  const articleSel = h('select', { class: 'input' }, h('option', { value: '' }, '选择要发布的文章'));
  const chapterSel = h('select', { class: 'input' }, h('option', { value: '' }, '发布文章正文（整篇）'));
  const titleInput = h('input', { class: 'input', type: 'text', placeholder: '留空 = 使用文章 / 章节标题', maxlength: '200' });
  const tagsInput = h('input', { class: 'input', type: 'text', placeholder: '标签，用逗号或空格分隔，如：原创, 公路文', maxlength: '200' });
  const modeSelect = h('select', { class: 'input' },
    h('option', { value: 'assist' }, '仅预填（推荐：由我在电脑浏览器里确认发布）'),
    h('option', { value: 'draft' }, '存为草稿'),
    h('option', { value: 'auto' }, '自动发布'),
  );
  const placeholderCheck = h('input', { type: 'checkbox' });
  const publishBtn = h('button', { class: 'btn primary small', type: 'button' }, '发布到老福特');
  const publishResult = h('div');
  const publishCard = h('div', { class: 'card' },
    h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '发布到老福特'),
    h('div', { class: 'hint', style: { marginBottom: '10px' } }, '通过电脑端浏览器打开老福特「文字」发文弹窗。当前版本只支持「文字」发布（不支持长文章 / 长篇合集章节）；手机只负责触发，电脑浏览器完成填写与发布。'),
    h('div', { class: 'field' }, h('label', null, '文章 *'), articleSel),
    h('div', { class: 'field' }, h('label', null, '章节（可选）'), chapterSel),
    h('div', { class: 'field' }, h('label', null, '发布标题（可改）'), titleInput),
    h('div', { class: 'field' }, h('label', null, '标签'), tagsInput),
    h('div', { class: 'field' }, h('label', null, '发布方式'), modeSelect),
    h('label', { class: 'check' }, placeholderCheck, '正文含图片时，自动 / 草稿模式允许用 [图片] 占位（否则会被阻止）'),
    h('div', { class: 'row', style: { marginTop: '10px' } }, publishBtn),
    publishResult,
  );

  function paintStatus(statusInput) {
    const status = statusInput || {};
    clear(statusCard);
    statusCard.appendChild(h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '老福特状态'));
    const available = !!status.available;
    const logged = !!status.logged_in;
    statusCard.appendChild(h('div', { class: 'row' },
      h('span', { class: 'badge ' + (available ? 'success' : 'danger') }, available ? '功能可用' : '功能不可用'),
      h('span', { class: 'badge ' + (logged ? 'success' : 'warning') }, logged ? '已登录' : '未登录'),
      status.browser_running ? h('span', { class: 'badge primary' }, '电脑浏览器已打开') : null,
    ));
    if (status.account_name) statusCard.appendChild(h('div', { class: 'small', style: { marginTop: '8px' } }, '账号：' + status.account_name));
    if (status.message) statusCard.appendChild(h('div', { class: 'hint', style: { marginTop: '8px' } }, status.message));
    const login = status.login || {};
    if (login.running) {
      statusCard.appendChild(h('div', { class: 'banner', style: { marginTop: '10px' } }, '等待你在电脑浏览器里完成登录…手机端会自动检测，登录成功后这里会变成「已登录」。'));
    } else if (login.ok === false && login.error) {
      statusCard.appendChild(h('div', { class: 'banner error', style: { marginTop: '10px' } }, '登录未完成：' + login.error));
    } else if (login.ok === true && login.logged_in) {
      statusCard.appendChild(h('div', { class: 'banner success', style: { marginTop: '10px' } }, '登录成功。'));
    } else if (login.ok === true && login.logged_in === false) {
      statusCard.appendChild(h('div', { class: 'banner warn', style: { marginTop: '10px' } }, '登录窗口已关闭，但还没有检测到登录。请重新点击「打开登录页」。'));
    }
    const btnLogin = h('button', { class: 'btn primary small', type: 'button', disabled: !available || !!login.running }, login.running ? '等待电脑上登录…' : '打开登录页（在电脑上）');
    btnLogin.addEventListener('click', async () => {
      btnLogin.disabled = true;
      try {
        const res = await api('/api/mobile/lofter/login', { method: 'POST' });
        toast((res && res.message) || '已请求在电脑上打开登录页');
        startLoginPolling();
        await loadStatus(false);
      } catch (err) {
        if (err.status !== 401) {
          toast('打开登录页失败：' + err.message, 'error');
          btnLogin.disabled = false;
        }
      }
    });
    const btnRefresh = h('button', { class: 'btn small', type: 'button' }, '刷新状态');
    btnRefresh.addEventListener('click', () => { loadStatus(true); });
    const btnLogout = h('button', { class: 'btn danger small', type: 'button', disabled: !available }, '退出登录');
    btnLogout.addEventListener('click', async () => {
      const ok = await confirmDialog('退出登录会关闭电脑端浏览器并清除老福特会话与本地浏览器配置，确定吗？', { title: '退出老福特登录', confirmText: '退出登录', danger: true });
      if (!ok) return;
      btnLogout.disabled = true;
      try {
        const res = await api('/api/mobile/lofter/logout', { method: 'POST' });
        toast((res && res.message) || '已退出登录');
        paintStatus(res);
      } catch (err) {
        if (err.status !== 401) {
          toast('退出登录失败：' + err.message, 'error');
          btnLogout.disabled = false;
        }
      }
    });
    statusCard.appendChild(h('div', { class: 'row', style: { marginTop: '12px' } }, btnLogin, btnRefresh, btnLogout));
  }

  function startLoginPolling() {
    if (pollTimer) return;
    loginPolls = 0;
    pollTimer = setInterval(async () => {
      loginPolls += 1;
      if (!ctx.alive()) { clearInterval(pollTimer); pollTimer = null; return; }
      try {
        const data = await api('/api/mobile/lofter/status');
        if (!ctx.alive()) return;
        paintStatus(data);
        const login = data.login || {};
        if (data.logged_in || (login.ok === false && !login.running) || loginPolls > 140) {
          clearInterval(pollTimer);
          pollTimer = null;
          if (data.logged_in) loadDrafts(false);
        }
      } catch (err) {
        if (err.status === 401) { clearInterval(pollTimer); pollTimer = null; }
      }
    }, 2500);
  }

  async function loadStatus(showToast) {
    try {
      const data = await api('/api/mobile/lofter/status');
      if (!ctx.alive()) return null;
      paintStatus(data);
      if ((data.login || {}).running) startLoginPolling();
      if (showToast) toast('状态已刷新');
      return data;
    } catch (err) {
      if (err.status !== 401) {
        clear(statusCard);
        statusCard.appendChild(h('div', { class: 'banner error' }, '读取老福特状态失败：' + err.message));
      }
      return null;
    }
  }

  function paintDrafts() {
    clear(draftsBody);
    if (!drafts.length) {
      draftsBody.appendChild(h('div', { class: 'empty' }, '还没有草稿列表。登录老福特后点「刷新草稿箱」从老福特读取。'));
      return;
    }
    const allCheck = h('input', { type: 'checkbox' });
    allCheck.checked = drafts.every((d) => selectedDrafts.has(String(d.id)));
    allCheck.addEventListener('change', () => {
      selectedDrafts.clear();
      if (allCheck.checked) for (const d of drafts) selectedDrafts.set(String(d.id), d);
      paintDrafts();
    });
    draftsBody.appendChild(h('label', { class: 'check', style: { marginTop: '8px' } }, allCheck, '全选（' + drafts.length + ' 篇）'));
    const list = h('div', { class: 'list card pad0', style: { marginTop: '4px' } });
    for (const draft of drafts) {
      const id = String(draft.id);
      const checkbox = h('input', { type: 'checkbox' });
      checkbox.checked = selectedDrafts.has(id);
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) selectedDrafts.set(id, draft); else selectedDrafts.delete(id);
        const importButton = draftsBody.querySelector('[data-role="import-drafts"]');
        if (importButton) importButton.textContent = '导入选中（' + selectedDrafts.size + '）';
        if (importButton) importButton.disabled = importing || selectedDrafts.size === 0 || selectedDrafts.size === 0;
      });
      const kindLabel = draft.kind === 'long' ? '长文章' : (draft.kind === 'text' ? '文字' : (draft.kind || '草稿'));
      list.appendChild(h('label', { class: 'list-item', style: { cursor: 'pointer' } },
        checkbox,
        h('div', { class: 'li-main' },
          h('div', { class: 'li-title' }, draft.title || '（无标题）'),
          h('div', { class: 'li-meta' },
            h('span', { class: 'badge' }, kindLabel),
            draft.updated_at ? h('span', null, formatTime(draft.updated_at)) : null,
            draft.word_count ? h('span', null, draft.word_count + ' 字') : null,
          ),
        ),
      ));
    }
    draftsBody.appendChild(list);
    const importBtn = h('button', { class: 'btn primary small', type: 'button', disabled: importing || selectedDrafts.size === 0, dataset: { role: 'import-drafts' } }, '导入选中（' + selectedDrafts.size + '）');
    importBtn.addEventListener('click', importSelected);
    draftsBody.appendChild(h('div', { class: 'row', style: { marginTop: '10px' } }, importBtn));
  }

  async function loadDrafts(showToast) {
    if (loadingDrafts) return;
    loadingDrafts = true;
    refreshDraftsBtn.disabled = true;
    clear(importResultBox);
    importResultBox.appendChild(h('div', { class: 'loading inline' }, h('span', { class: 'spinner' }), '正在通过电脑端浏览器读取老福特草稿箱，可能需要几十秒…'));
    try {
      const data = await api('/api/mobile/lofter/drafts');
      if (!ctx.alive()) return;
      drafts = data.items || [];
      selectedDrafts.clear();
      clear(importResultBox);
      paintDrafts();
      if (showToast) toast('找到 ' + drafts.length + ' 篇草稿');
    } catch (err) {
      if (err.status !== 401) {
        clear(importResultBox);
        importResultBox.appendChild(h('div', { class: 'banner error' }, '读取草稿箱失败：' + err.message));
      }
    } finally {
      loadingDrafts = false;
      refreshDraftsBtn.disabled = false;
    }
  }

  async function importSelected() {
    if (importing) return;
    const chosen = Array.from(selectedDrafts.values());
    if (!chosen.length) { toast('请先勾选要导入的草稿', 'error'); return; }
    importing = true;
    clear(importResultBox);
    importResultBox.appendChild(h('div', { class: 'loading inline' }, h('span', { class: 'spinner' }), '正在抓取草稿正文并导入文章库（' + chosen.length + ' 篇），可能需要 1–3 分钟…'));
    try {
      const res = await api('/api/mobile/lofter/drafts/import', { method: 'POST', body: { drafts: chosen } });
      if (!ctx.alive()) return;
      clear(importResultBox);
      importResultBox.appendChild(h('div', { class: 'banner ' + ((res.failed || 0) > 0 ? 'warn' : 'success'), style: { marginTop: '10px' } },
        '导入完成：新增 ' + (res.imported || 0) + ' · 更新 ' + (res.updated || 0) + ' · 跳过 ' + (res.skipped || 0) + ' · 失败 ' + (res.failed || 0)));
      const list = h('div', { class: 'list card pad0', style: { marginTop: '8px' } });
      const labels = { imported: '新增', updated: '更新', skipped: '跳过', failed: '失败' };
      for (const item of (res.items || [])) {
        const status = item.status || 'failed';
        list.appendChild(h('div', { class: 'list-item', style: { cursor: 'default' } },
          h('div', { class: 'li-main' },
            h('div', { class: 'li-title' }, item.title || ('草稿 ' + (item.remote_id || ''))),
            h('div', { class: 'li-sub' }, item.error || (item.article_id ? '文章 #' + item.article_id : '')),
          ),
          h('span', { class: 'badge ' + (status === 'failed' ? 'danger' : (status === 'skipped' ? '' : 'success')) }, labels[status] || status),
        ));
      }
      if ((res.items || []).length) importResultBox.appendChild(list);
      selectedDrafts.clear();
      if ((res.imported || 0) + (res.updated || 0) > 0) toast('已导入 ' + ((res.imported || 0) + (res.updated || 0)) + ' 篇，文章库已更新');
    } catch (err) {
      if (err.status !== 401) {
        clear(importResultBox);
        importResultBox.appendChild(h('div', { class: 'banner error' }, '导入失败：' + err.message));
      }
    } finally {
      importing = false;
      paintDrafts();
    }
  }
  refreshDraftsBtn.addEventListener('click', () => { loadDrafts(true); });

  articleSel.addEventListener('change', async () => {
    const id = articleSel.value ? Number(articleSel.value) : null;
    clear(chapterSel);
    chapterSel.appendChild(h('option', { value: '' }, '发布文章正文（整篇）'));
    if (!id) return;
    try {
      const article = await api('/api/articles/' + id);
      if (!ctx.alive()) return;
      for (const chapter of (article.chapters || [])) {
        chapterSel.appendChild(h('option', { value: String(chapter.id) }, chapter.title || ('章节 #' + chapter.id)));
      }
      if (!titleInput.dataset.touched) titleInput.value = article.title || '';
    } catch (err) {
      if (err.status !== 401) toast('读取文章失败：' + err.message, 'error');
    }
  });
  chapterSel.addEventListener('change', () => {
    const option = chapterSel.selectedOptions && chapterSel.selectedOptions[0];
    if (option && option.value) titleInput.value = option.textContent || '';
  });
  titleInput.addEventListener('input', () => { titleInput.dataset.touched = '1'; });

  publishBtn.addEventListener('click', async () => {
    if (publishing) return;
    const articleId = articleSel.value ? Number(articleSel.value) : null;
    if (!articleId) { toast('请先选择要发布的文章', 'error'); return; }
    const mode = modeSelect.value;
    if (mode === 'auto') {
      const ok = await confirmDialog('将自动点击老福特「发布」按钮。发布结果会尽量校验，但请确保内容已确认无误。继续？', { title: '自动发布', confirmText: '自动发布', danger: true });
      if (!ok) return;
    } else if (mode === 'draft') {
      const ok = await confirmDialog('将在电脑浏览器里点击「存为草稿」。继续？', { title: '存为草稿', confirmText: '存为草稿' });
      if (!ok) return;
    }
    publishing = true;
    publishBtn.disabled = true;
    clear(publishResult);
    publishResult.appendChild(h('div', { class: 'loading inline' }, h('span', { class: 'spinner' }), mode === 'assist' ? '正在电脑浏览器里预填发文弹窗，请稍候…' : '正在电脑浏览器里执行发布，可能需要 1–2 分钟…'));
    const body = { article_id: articleId, mode, allow_image_placeholders: placeholderCheck.checked };
    if (titleInput.value.trim()) body.title = titleInput.value.trim();
    if (tagsInput.value.trim()) body.tags = tagsInput.value.trim();
    if (chapterSel.value) body.chapter_id = Number(chapterSel.value);
    try {
      const res = await api('/api/mobile/lofter/publish', { method: 'POST', body });
      if (!ctx.alive()) return;
      clear(publishResult);
      const ok = !!res.ok;
      const statusLabels = { filled: '已预填，请在电脑浏览器确认发布', published: '发布成功', draft_saved: '已存为草稿', failed: '失败' };
      publishResult.appendChild(h('div', { class: 'banner ' + (ok ? 'success' : 'error'), style: { marginTop: '10px' } },
        (statusLabels[res.status] || ('状态：' + res.status)) + (res.message ? ' · ' + res.message : '') + (res.error ? ' · ' + res.error : '')));
      if (Array.isArray(res.warnings) && res.warnings.length) {
        publishResult.appendChild(h('div', { class: 'banner warn', style: { marginTop: '6px' } }, '提示：' + res.warnings.join('；')));
      }
      if (res.title) publishResult.appendChild(h('div', { class: 'hint', style: { marginTop: '6px' } }, '标题：' + res.title));
      if (res.tags && res.tags.length) publishResult.appendChild(h('div', { class: 'hint' }, '标签：' + res.tags.join('、')));
    } catch (err) {
      if (err.status !== 401) {
        clear(publishResult);
        publishResult.appendChild(h('div', { class: 'banner error', style: { marginTop: '10px' } }, '发布失败：' + err.message));
      }
    } finally {
      publishing = false;
      publishBtn.disabled = false;
    }
  });

  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'page-title' }, '老福特'),
    h('div', { class: 'banner' }, '老福特登录、草稿抓取与发布都由电脑端浏览器自动化完成，手机只负责触发与查看结果；请确保电脑端已安装 Playwright 与可用浏览器（Edge / Chrome）。'),
    statusCard,
    draftsCard,
    publishCard,
  ));

  const status = await loadStatus(false);
  if (!ctx.alive()) return;
  try {
    const data = await api('/api/articles');
    publishArticles = data.items || [];
    for (const article of publishArticles) {
      articleSel.appendChild(h('option', { value: String(article.id) }, article.title || '未命名'));
    }
  } catch (err) { /* 发布下拉框留空 */ }
  if (status && status.logged_in) loadDrafts(false);
  state.viewCleanup = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
}

/* ============================================================ 配对与连接 */
async function renderPairInfo(view, params, ctx) {
  try { await ping(); } catch (err) { /* ignore */ }
  if (!ctx.alive()) return;
  const pingInfo = state.pingInfo;
  const token = state.token || '';
  let visible = false;
  const mask = '•'.repeat(Math.min(48, Math.max(16, token.length)));
  const tokenEl = h('div', { class: 'code' }, mask);
  const toggleBtn = h('button', { class: 'btn tiny', type: 'button' }, '显示');
  toggleBtn.addEventListener('click', () => {
    visible = !visible;
    tokenEl.textContent = visible ? token : mask;
    toggleBtn.textContent = visible ? '隐藏' : '显示';
  });
  const copyBtn = h('button', { class: 'btn tiny', type: 'button' }, '复制令牌');
  copyBtn.addEventListener('click', async () => {
    const ok = await copyText(token);
    toast(ok ? '令牌已复制' : '已显示令牌，请手动复制');
  });
  const repairBtn = h('button', { class: 'btn danger small', type: 'button' }, '重新配对');
  repairBtn.addEventListener('click', async () => {
    const ok = await confirmDialog('清除手机上的配对令牌并回到配对页？之后需要重新扫码或输入新令牌。', { title: '重新配对', confirmText: '重新配对', danger: true });
    if (!ok) return;
    state.token = '';
    state.info = null;
    state.authMessage = '';
    try { localStorage.removeItem(TOKEN_KEY); } catch (err) { /* ignore */ }
    go('pairing', {}, { replace: true });
  });
  view.appendChild(h('div', { class: 'page' },
    h('div', { class: 'page-title' }, '配对与连接'),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '配对令牌'),
      tokenEl,
      h('div', { class: 'row', style: { marginTop: '10px' } }, toggleBtn, copyBtn, repairBtn),
      h('div', { class: 'hint', style: { marginTop: '8px' } }, '令牌保存在这台手机的浏览器本地存储里，只随请求头发给电脑端；电脑端「手机同步」页可以显示 / 复制 / 重新生成令牌。'),
    ),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '连接信息'),
      h('div', { class: 'kv' },
        h('dt', null, '状态'), h('dd', null, state.online ? '已连接' : '连接断开'),
        h('dt', null, '服务'), h('dd', null, pingInfo ? (pingInfo.name + ' v' + pingInfo.version) : '未知'),
        h('dt', null, '地址'), h('dd', null, location.origin + '/m/'),
      ),
      h('div', { class: 'hint', style: { marginTop: '8px' } }, '在电脑端「手机同步」页开启同步后，用手机扫描二维码即可自动带上令牌；也可以复制令牌到配对页手动粘贴。'),
    ),
    h('div', { class: 'banner' }, '手机版不提供生图 / 本地生图 / 图片库；提示词工坊只写提示词，AI 助手的生图类工具已禁用。'),
  ));
}

/* ================================================================== 配对页 */
async function renderPairing(view, params, ctx) {
  const tokenInput = h('input', { type: 'text', placeholder: '粘贴配对令牌', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', 'aria-label': '配对令牌' });
  const initialMessage = state.authMessage || '';
  const messageBox = h('div', { class: 'banner error', hidden: !initialMessage }, initialMessage);
  const connectBtn = h('button', { class: 'btn primary block', type: 'submit' }, '连接电脑');
  const form = h('form', { class: 'field' },
    h('label', null, '配对令牌'),
    tokenInput,
    messageBox,
    connectBtn,
  );
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const token = tokenInput.value.trim();
    if (!token) {
      messageBox.textContent = '请先输入配对令牌。';
      messageBox.hidden = false;
      tokenInput.focus();
      return;
    }
    connectBtn.disabled = true;
    connectBtn.textContent = '正在连接…';
    const previous = state.token;
    state.token = token;
    try {
      const info = await api('/api/mobile/info');
      state.info = info;
      state.authMessage = '';
      try { localStorage.setItem(TOKEN_KEY, token); } catch (err) { /* ignore */ }
      toast('连接成功');
      go('library', {}, { replace: true });
    } catch (err) {
      state.token = previous;
      messageBox.textContent = (err && err.status === 401)
        ? '配对令牌不正确或已失效，请检查电脑端「手机同步」页面上的令牌 / 二维码。'
        : ((err && err.message) || '连接失败');
      messageBox.hidden = false;
    } finally {
      connectBtn.disabled = false;
      connectBtn.textContent = '连接电脑';
    }
  });

  view.appendChild(h('div', { class: 'pairing-wrap' },
    h('div', { class: 'pairing-logo' }, 'S'),
    h('h1', null, 'StoryLoom 手机版'),
    h('p', { class: 'lead' }, '和电脑版共用同一份作品库与 AI 配置，同一个 Wi-Fi 下即改即同步。手机版不提供生图功能，其余功能（文章、写作、助手、角色、提示词、老福特等）都保留。'),
    h('div', { class: 'card' }, form),
    h('div', { class: 'card' },
      h('div', { class: 'card-title' }, h('span', { class: 'bar' }), '如何配对'),
      h('ol', { class: 'steps' },
        h('li', null, '在电脑上打开 StoryLoom，进入左侧「手机同步」页面。'),
        h('li', null, '点击「开启手机同步」，等待页面显示地址与二维码。'),
        h('li', null, '用手机扫描二维码，或把电脑上的配对令牌粘贴到上方。'),
        h('li', null, '确保手机和电脑连接同一个 Wi-Fi（或手机热点）。'),
      ),
    ),
    h('p', { class: 'hint' }, '连不上？请检查：电脑端是否已开启手机同步；Windows 防火墙是否允许「专用网络」访问；路由器是否开启了 AP 隔离（客人网络 / 隔离模式）；手机与电脑是否在同一网段。'),
  ));
}

/* ================================================================== 注册 */
registerView('more', { tab: 'more', title: '更多' }, renderMore);
registerView('prompts', { tab: 'more', title: '提示词工坊' }, renderPrompts);
registerView('styles', { tab: 'more', title: '风格模板' }, renderStyles);
registerView('relations', { tab: 'more', title: '关系网' }, renderRelations);
registerView('settings', { tab: 'more', title: 'AI 接入设置' }, renderSettings);
registerView('lofter', { tab: 'more', title: '老福特' }, renderLofter);
registerView('pairinfo', { tab: 'more', title: '配对与连接' }, renderPairInfo);
registerView('pairing', { tab: '', title: '配对手机' }, renderPairing);
