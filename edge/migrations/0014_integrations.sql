CREATE TABLE IF NOT EXISTS integration_flags(
 shop TEXT NOT NULL REFERENCES shops(id),
 provider TEXT NOT NULL CHECK(provider IN ('n8n','sheets')),
 enabled INTEGER NOT NULL CHECK(enabled IN(0,1)),
 PRIMARY KEY(shop,provider)
);
CREATE TABLE IF NOT EXISTS shop_sheets(
 id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id),
 title TEXT NOT NULL, sheet_id TEXT, data TEXT, created INTEGER NOT NULL DEFAULT(unixepoch()),
 UNIQUE(shop,sheet_id), CHECK((sheet_id IS NULL)<>(data IS NULL))
);
CREATE INDEX IF NOT EXISTS sheet_owner ON shop_sheets(shop,created);
