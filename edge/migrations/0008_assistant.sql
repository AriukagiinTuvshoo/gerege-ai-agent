CREATE TABLE IF NOT EXISTS assistant_settings (
 shop_id TEXT PRIMARY KEY REFERENCES shops(id), tone TEXT NOT NULL, emoji INTEGER NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS conversation_age ON conversations(updated);
