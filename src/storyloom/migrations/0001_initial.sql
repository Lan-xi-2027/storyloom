CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    format TEXT NOT NULL DEFAULT 'markdown',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chapters_article ON chapters(article_id, position);

CREATE TABLE IF NOT EXISTS prompt_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL,
    chapter_id INTEGER REFERENCES chapters(id) ON DELETE SET NULL,
    style_id TEXT NOT NULL,
    style_name TEXT NOT NULL,
    source_text TEXT NOT NULL,
    scene_count INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    create_image INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES prompt_runs(id) ON DELETE CASCADE,
    scene_index INTEGER NOT NULL,
    source_quote TEXT NOT NULL DEFAULT '',
    positive_en TEXT NOT NULL DEFAULT '',
    negative_en TEXT NOT NULL DEFAULT '',
    style_en TEXT NOT NULL DEFAULT '',
    positive_zh TEXT NOT NULL DEFAULT '',
    negative_zh TEXT NOT NULL DEFAULT '',
    style_zh TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    final_positive TEXT NOT NULL DEFAULT '',
    token_warning INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_prompt_items_run ON prompt_items(run_id, scene_index);

CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_item_id INTEGER REFERENCES prompt_items(id) ON DELETE SET NULL,
    run_id INTEGER REFERENCES prompt_runs(id) ON DELETE SET NULL,
    path TEXT NOT NULL DEFAULT '',
    seed INTEGER,
    backend TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    payload TEXT NOT NULL DEFAULT '{}',
    result TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version = 1;
