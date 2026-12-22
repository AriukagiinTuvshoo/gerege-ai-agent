CREATE TABLE IF NOT EXISTS autopilot (
 shop TEXT PRIMARY KEY REFERENCES shops(id), page TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN(0,1)),
 excluded TEXT NOT NULL CHECK(json_valid(excluded)), revision INTEGER NOT NULL DEFAULT 1,
 since INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE TABLE IF NOT EXISTS bot_quotes (
 shop TEXT NOT NULL REFERENCES shops(id), page TEXT NOT NULL, kind TEXT NOT NULL,
 mid TEXT NOT NULL, product TEXT, qty INTEGER, amount INTEGER, revision INTEGER NOT NULL,
 post TEXT, order_id TEXT REFERENCES shop_orders(id), reply TEXT NOT NULL,
 PRIMARY KEY(shop,page,kind,mid)
);
CREATE INDEX IF NOT EXISTS bot_orders ON bot_quotes(shop,order_id);
