CREATE TABLE IF NOT EXISTS conversations (
 shop TEXT NOT NULL REFERENCES shops(id), thread TEXT NOT NULL,
 prior TEXT NOT NULL DEFAULT '', takeover INTEGER NOT NULL DEFAULT 0,
 reason TEXT NOT NULL DEFAULT '', updated INTEGER NOT NULL,
 PRIMARY KEY(shop, thread)
);
CREATE TABLE IF NOT EXISTS sync_events (
 shop TEXT NOT NULL REFERENCES shops(id), event_id TEXT NOT NULL, provider TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('sending','sent','review')), created INTEGER NOT NULL,
 PRIMARY KEY(shop, event_id, provider)
);
CREATE INDEX IF NOT EXISTS events_by_shop ON sync_events(shop,created);
CREATE TABLE IF NOT EXISTS usage_limits (
 bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS limits_expiry ON usage_limits(expires);
