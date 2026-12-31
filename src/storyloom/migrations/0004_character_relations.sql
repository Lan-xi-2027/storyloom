CREATE TABLE IF NOT EXISTS character_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    target_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source_id, target_id, label)
);
CREATE INDEX IF NOT EXISTS idx_character_relations_source ON character_relations(source_id);
CREATE INDEX IF NOT EXISTS idx_character_relations_target ON character_relations(target_id);

PRAGMA user_version = 4;
