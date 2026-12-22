CREATE TABLE IF NOT EXISTS fb_dispatch(
 shop_id TEXT NOT NULL REFERENCES shops(id), page_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('message','comment')), mid TEXT NOT NULL,
 sender TEXT NOT NULL, created INTEGER NOT NULL, status TEXT NOT NULL,
 public_status TEXT NOT NULL DEFAULT 'none',rule_id INTEGER,recipient_id TEXT,
 updated INTEGER NOT NULL DEFAULT(unixepoch()), PRIMARY KEY(page_id,kind,mid)
);
CREATE INDEX IF NOT EXISTS dispatch_owner ON fb_dispatch(shop_id,updated);
CREATE INDEX IF NOT EXISTS dispatch_followup ON fb_dispatch(shop_id,page_id,recipient_id,created);
