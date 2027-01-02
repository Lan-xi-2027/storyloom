-- 0007: LOFTER integration. Only adds new tables; existing tables are untouched.

CREATE TABLE IF NOT EXISTS platform_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    remote_id TEXT NOT NULL,
    remote_type TEXT NOT NULL DEFAULT '',
    article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL,
    remote_title TEXT NOT NULL DEFAULT '',
    remote_updated_at TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    last_imported_at TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    UNIQUE(platform, remote_id)
);

CREATE INDEX IF NOT EXISTS idx_platform_links_article ON platform_links(article_id);
CREATE INDEX IF NOT EXISTS idx_platform_links_platform ON platform_links(platform);

-- Optional cache of the last draft-box listing (used for offline display only;
-- the live list is always re-fetched through the browser). No cookies/tokens.
CREATE TABLE IF NOT EXISTS lofter_drafts_cache (
    remote_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    word_count INTEGER,
    cached_at TEXT NOT NULL DEFAULT ''
);

PRAGMA user_version = 7;
