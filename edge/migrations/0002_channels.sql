CREATE TABLE IF NOT EXISTS fb_flow (
 shop_id TEXT PRIMARY KEY REFERENCES shops(id), state TEXT NOT NULL,
 browser TEXT NOT NULL, expires INTEGER NOT NULL, choices TEXT
);
CREATE TABLE IF NOT EXISTS fb_pages (
 shop_id TEXT PRIMARY KEY REFERENCES shops(id), page_id TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL, secret TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','active'))
);
CREATE TABLE IF NOT EXISTS fb_inbox (
 shop_id TEXT NOT NULL REFERENCES shops(id), page_id TEXT NOT NULL,
 mid TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL,
 created INTEGER NOT NULL, PRIMARY KEY(page_id,mid)
);
CREATE INDEX IF NOT EXISTS fb_inbox_shop ON fb_inbox(shop_id,created);
