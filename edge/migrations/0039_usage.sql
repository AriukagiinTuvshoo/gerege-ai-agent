CREATE TABLE IF NOT EXISTS usage_daily(
 shop TEXT NOT NULL REFERENCES shops(id),day INTEGER NOT NULL,
 samples INTEGER NOT NULL DEFAULT 0,reads INTEGER NOT NULL DEFAULT 0,writes INTEGER NOT NULL DEFAULT 0,
 measured INTEGER NOT NULL DEFAULT 0,elapsed INTEGER NOT NULL DEFAULT 0,duplicates INTEGER NOT NULL DEFAULT 0,
 handoffs INTEGER NOT NULL DEFAULT 0,ai_calls INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(shop,day)
);
CREATE INDEX IF NOT EXISTS inbox_recent_sender ON fb_inbox(shop_id,page_id,created,sender);
CREATE INDEX IF NOT EXISTS owner_page_check ON page_checks(shop,page,id);
CREATE INDEX IF NOT EXISTS fb_dispatch_created ON fb_dispatch(shop_id,created);
